"""Kata CLI — Karpathy Development Cycle + Fable Method.

Modos:
  --init <task>     Cria .kata/<task>.yaml com template
  (sem args)        Ciclo: FIT, THINK, SIMPLIFY, INTENT, SURGICAL, VERIFY, ARTIFACT, REPORT
  --check-only      Roda só o passo 4 (lint + test + coverage)
  --plan            Modo planejamento (FIT → THINK, para)
  --task <name>     Retoma tarefa específica
  --judge           Modo adversarial verification (caça fraudes em tarefa concluída)
  --task <name> --judge     Verifica tarefa específica adversarialmente
  --report          Gera relatório outcome-first de tarefa concluída (usa --task ou branch)
  --audit           Gradua as fases da tarefa: followed/skipped/faked/degraded
                    (usa --task ou branch)
  --doctor          Confere se as skills de fase estão instaladas em cada frontend

Port do `scripts/karpathy_cycle.py` do mushin, usando `.kata/` e
lógica de verificação modularizada em `kata.verify` e `kata.fit`.

Inspirado no Karpathy Development Cycle e no The Fable Method
(https://github.com/Sahir619/fable-method).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from kata import __version__
from kata.config import (
    DEFAULT_GATE,
    ConfigError,
    VerifyConfig,
    config_path,
    load_verify_config,
)
from kata.fit import (
    diff_stats_detail,
    is_trivial,
    neighbor_notes,
    untracked_stats,
    window_stats_detail,
)
from kata.init_config import SemProposta, detecta, renderiza
from kata.install import FRONTENDS_VALIDOS, config_dir_de, run_install, run_uninstall
from kata.judge import (
    _read_baseline_ref,
    is_debris_file,
    judge_task,
    record_baseline_ref,
)
from kata.profile import project_profile

# S7-refactor: I/O de relatório/auditoria vive em report.py. O cli re-exporta
# os nomes para que testes que patcham `kata.cli._print_header` etc.
# continuem a funcionar — o import também garante que as referências abaixo
# (main, _step_report, _step_artifact) resolvam os mesmos objetos.
from kata.report import (  # noqa: E402
    _audit_task,
    _format_auth_line,
    _format_intent_line,
    _format_pending_line,
    _format_twins_line,
    _print_audit,
    _print_doctor,
    _print_header,
    _print_judge_verdict,
)
from kata.sizing import (
    HIGH_RISK_FLAGS,
    LINES_METRIC,
    classify_change,
    detect_risk_flags,
    effective_risk_flags,
    risk_requires_full,
    risk_waivers,
    trivial_admits,
)
from kata.skills import DOMAIN_SKILLS, doctor
from kata.verify import (
    COMMAND_LABELS,
    ROLE_LABELS,
    VERIFY_FIELDS,
    _commit_exists,
    changed_files,
    consistency_failures,
    run_all,
    search_pattern,
)

try:
    import yaml

    _HAS_YAML = True
    _YAML_ERRORS: tuple[type[BaseException], ...] = (yaml.YAMLError,)
except ImportError:
    _HAS_YAML = False
    _YAML_ERRORS = ()

# ── helpers ──────────────────────────────────────────────────────────────

_TASK_WHITESPACE = re.compile(r"\s")

# Hard bound (Fable Step 5): após este número de tentativas de verificação
# falhas, o ciclo devolve a tarefa ao usuário em vez de continuar o loop
# fix-verify indefinidamente.
MAX_VERIFY_ATTEMPTS = 3

# Versão do schema de .kata/<task>.yaml (CR-014/S5). O --init grava no topo
# do template; a leitura tolera ausência (YAMLs antigos) tratando como 1.
# Quando uma mudança obrigatória for necessária, incremente e falhe com
# mensagem clara em vez de .get() silencioso. A leitura vive em
# _deserialize — sem ela, o mecanismo era write-only (K-14).
SCHEMA_VERSION = 1

# Extensões que _task_path pode concatenar, conforme PyYAML esteja
# presente ou não. A validação rejeita as duas independentemente.
_SERIALIZATION_EXTS = (".yaml", ".yml", ".json")


def _cwd() -> Path:
    """Retorna o diretório de trabalho atual."""
    return Path.cwd()


def _kata_dir() -> Path:
    """Retorna o diretório .kata/ no CWD."""
    return _cwd() / ".kata"


class _Dumper(yaml.SafeDumper):
    """Dumper que mantém strings multilinha legíveis.

    Sem isto, `yaml.dump` escolhe escalar entre aspas e, para preservar o
    `\\n` no folding do YAML, emite uma linha em branco entre cada linha do
    texto: o round-trip é exato, mas o arquivo que o humano lê — `done`,
    `unknowns`, `twins.result` — vira ilegível. O bloco literal (`|`) é o que
    qualquer pessoa espera encontrar num YAML de tarefa (A15).
    """


def _representa_str(dumper: yaml.SafeDumper, data: str) -> yaml.Node:
    estilo = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=estilo)


_Dumper.add_representer(str, _representa_str)


def _serialize(data: dict[str, Any]) -> str:
    if _HAS_YAML:
        return yaml.dump(
            data,
            Dumper=_Dumper,
            allow_unicode=True,
            sort_keys=False,
            default_flow_style=False,
        )
    return json.dumps(data, ensure_ascii=False, indent=2)


def _save_task(path: Path, data: dict[str, Any]) -> None:
    """Persiste a tarefa com replace atômico para permitir retomada segura."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(_serialize(data))
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _deserialize(text: str) -> dict[str, Any]:
    """Lê o YAML/JSON da tarefa, levantando ValueError nomeado se ilegível.

    Doutrina R11-1: arquivo malformado não pode virar traceback — traceback
    sai com código 1, o mesmo de REFUTED, tornando arquivo quebrado
    indistinguível de fraude encontrada para quem lê o exit code no CI.
    Os call sites capturam ValueError e imprimem mensagem clara.

    K-10: o topo precisa ser um mapa. `yaml.safe_load` devolve lista para
    um arquivo `- a\n- b` (lista é truthy, o `or {}` não converte) e o
    ciclo morria com `AttributeError: 'list' object has no attribute 'get'`
    — exatamente o traceback que esta doutrina proíbe.

    K-14: valida a versão do schema na leitura (ver SCHEMA_VERSION).
    """
    try:
        if _HAS_YAML:
            dados = yaml.safe_load(text)
            if dados is None:
                dados = {}
        else:
            dados = json.loads(text)
    except (*_YAML_ERRORS, json.JSONDecodeError) as exc:
        raise ValueError(f"arquivo de tarefa ilegível: {exc}") from exc
    if not isinstance(dados, dict):
        raise ValueError(
            f"arquivo de tarefa deve ter um mapa no topo (veio {type(dados).__name__})"
        )
    # K-14: valida a versão do schema na LEITURA. Antes, o mecanismo era
    # write-only (o --init gravava, ninguém lia) e a promessa do comentário
    # de SCHEMA_VERSION ("quando uma mudança obrigatória for necessária,
    # incremente e falhe com mensagem clara") não existia no código. Ausência
    # (YAMLs antigos) tolerada como 1.
    try:
        versao = int(dados.get("schema_version", SCHEMA_VERSION))
    except (TypeError, ValueError):
        raise ValueError(
            f"schema_version inválido: {dados.get('schema_version')!r} (esperava um inteiro)"
        ) from None
    if versao > SCHEMA_VERSION:
        raise ValueError(
            f"tarefa usa schema_version {versao}, mas este kata suporta até "
            f"{SCHEMA_VERSION} — atualize a ferramenta (pip install -U kata)"
        )
    return dados


_TaskView = Literal["artifact", "audit", "report"]


def _validate_task_view(data: dict[str, Any], view: _TaskView) -> None:
    """Valida os campos estruturais lidos pelo modo, sem exigir seções ausentes."""
    sections = {
        "artifact": ("surgical", "intent", "auth", "pending", "twins"),
        "audit": ("fit", "think", "simplify", "intent", "surgical", "verify", "twins", "preflight"),
        "report": (
            "fit",
            "think",
            "simplify",
            "intent",
            "surgical",
            "verify",
            "artifact",
            "auth",
            "pending",
            "twins",
        ),
    }
    for section in sections[view]:
        if section in data and not isinstance(data[section], dict):
            raise ValueError(f"{section}: esperava um mapa")

    files = data.get("surgical", {}).get("files", [])
    if not isinstance(files, list):
        raise ValueError("surgical.files: esperava uma lista de mapas")
    for index, entry in enumerate(files):
        field = f"surgical.files[{index}]"
        if not isinstance(entry, dict):
            raise ValueError(f"{field}: esperava um mapa")
        for key in ("path", "file"):
            if key in entry and not isinstance(entry[key], str):
                raise ValueError(f"{field}.{key}: esperava texto")

    if view == "report":
        coverage_pct = data.get("verify", {}).get("coverage_pct")
        if coverage_pct is not None and (
            isinstance(coverage_pct, bool) or not isinstance(coverage_pct, (int, float))
        ):
            raise ValueError("verify.coverage_pct: esperava um número ou nulo")
    elif view == "audit":
        missing = data.get("preflight", {}).get("skills_missing")
        if missing is not None and (
            not isinstance(missing, list) or not all(isinstance(skill, str) for skill in missing)
        ):
            raise ValueError("preflight.skills_missing: esperava uma lista de nomes ou nulo")


_PROFILE_DOMAINS = {"", "coding", "code", "devops", "data-analysis", "research", "docs"}
_PROFILE_KINDS = {"", "bugfix", "feature", "refactor", "docs", "infra", "review"}
_PROFILE_NOVELTY = {"", "low", "medium", "high"}
_PROFILE_COUPLING = {"", "local", "module", "service", "cross-service"}
_PROFILE_CRITICALITY = {"", "low", "normal", "high", "critical"}
_PROFILE_VERIFICATION = {"", "full", "partial", "observational", "none"}
_PROFILE_BANDS = {"", "T", "S", "M", "L", "XL"}
_PROFILE_PROJECT_BANDS = {"", "S", "M", "L", "XL"}
_PROFILE_CYCLES = {
    "",
    "trivial",
    "agile",
    "full",
    "plan-first",
    "question",
    "research",
    "inference",
}

_PHASE_ORDER = (
    "fit",
    "think",
    "simplify",
    "intent",
    "surgical",
    "declare",
    "verify",
    "twins",
    "artifact",
    "report",
    "judge",
)
_PHASE_REQUIRED = {
    "trivial": {"fit", "verify", "report"},
    "agile": {"fit", "think", "declare", "verify", "report"},
    "full": {"fit", "think", "verify", "report"},
    "plan-first": {"fit", "think"},
    "question": {"fit", "think"},
    "research": {"fit", "think"},
    "inference": {"fit"},
}
_PHASE_EXACT = {
    "trivial": {"fit", "verify", "report"},
    "agile": {"fit", "think", "declare", "verify", "report"},
    "plan-first": {"fit", "think"},
    "question": {"fit", "think"},
    "research": {"fit", "think"},
    "inference": {"fit"},
}


def _validate_phase_set(phase_set: Any, cycle: str) -> list[str]:
    """Valida os fragmentos de fase contra o ciclo escolhido.

    `phase_set` vazio é permitido em tarefas antigas e no template recém-
    criado. Quando preenchido, precisa ser uma sequência conhecida, sem
    duplicatas e compatível com o ciclo: `declare` não coexiste com
    SIMPLIFY/INTENT/SURGICAL; os ciclos curtos têm conjuntos exatos; o ciclo
    completo pode omitir fases de documentação, mas exige FIT/THINK/VERIFY/
    REPORT. `judge` só pode ser o último fragmento.
    """
    if phase_set is None:
        return []
    if not isinstance(phase_set, list):
        return ["fit.phase_set: esperava uma lista de fases"]
    if not phase_set:
        return []
    if any(not isinstance(fase, str) or fase not in _PHASE_ORDER for fase in phase_set):
        return [f"fit.phase_set: fase desconhecida ({', '.join(str(fase) for fase in phase_set)})"]
    if len(set(phase_set)) != len(phase_set):
        return ["fit.phase_set: fase repetida"]
    posicoes = [_PHASE_ORDER.index(fase) for fase in phase_set]
    if posicoes != sorted(posicoes):
        return ["fit.phase_set: fases fora de ordem"]
    if "judge" in phase_set[:-1]:
        return ["fit.phase_set: judge só pode ser o último fragmento"]
    if "declare" in phase_set and ({"simplify", "intent", "surgical"} & set(phase_set)):
        return ["fit.phase_set: declare não coexiste com simplify/intent/surgical"]
    if cycle in _PHASE_EXACT and set(phase_set) != _PHASE_EXACT[cycle]:
        esperado = " → ".join(fase for fase in _PHASE_ORDER if fase in _PHASE_EXACT[cycle])
        return [f"fit.phase_set: ciclo {cycle} exige {esperado}"]
    if cycle == "full":
        faltando = sorted(_PHASE_REQUIRED["full"] - set(phase_set))
        if faltando:
            return ["fit.phase_set: ciclo full exige " + ", ".join(faltando)]
        if "declare" in phase_set:
            return ["fit.phase_set: declare pertence ao kata-agile, não ao ciclo full"]
    return []


def _validate_fit_fields(data: dict[str, Any]) -> list[str]:
    """Valida os campos de dimensionamento do `fit` sem exigir que existam.

    O schema é escrito por agentes e por YAML à mão. Um `quality_bar: "foo"`
    ou `cycle: "fast"` não pode ser lido como default silencioso: o campo
    deixaria de rotear e o audit não teria como notar. Campos vazios são
    permitidos para tarefas antigas e para o template recém-criado.
    """
    fit = data.get("fit")
    if not isinstance(fit, dict):
        return []

    errors: list[str] = []
    blocos = {
        "project": {
            "profile": _PROFILE_PROJECT_BANDS,
            "verification": _PROFILE_VERIFICATION,
        },
        "change": {"band": _PROFILE_BANDS, "lines_metric": {"", LINES_METRIC}},
        "task_profile": {
            "domain": _PROFILE_DOMAINS,
            "kind": _PROFILE_KINDS,
            "novelty": _PROFILE_NOVELTY,
            "coupling": _PROFILE_COUPLING,
            "criticality": _PROFILE_CRITICALITY,
        },
    }
    for secao, campos in blocos.items():
        bloco = fit.get(secao)
        if bloco is None:
            continue
        if not isinstance(bloco, dict):
            errors.append(f"fit.{secao}: esperava um mapa")
            continue
        for campo, permitidos in campos.items():
            if campo not in bloco:
                continue
            valor = bloco.get(campo)
            if valor not in permitidos:
                errors.append(
                    f"fit.{secao}.{campo}: {valor!r} (esperava: {', '.join(sorted(permitidos))})"
                )

    campos_soltos = {
        "route": {"", "code-loop", "plan-first", "question", "research", "inference"},
        "trivial_kind": {"", "strict", "borda"},
        "quality_bar": {"", "gate", "gate+judge", "observational", "manual"},
        "acceptance_signal": {"", "verify-task", "smoke", "observation", "manual", "none"},
        "confidence": {"", "high", "medium", "low"},
        "verification_depth": {"", "smoke", "targeted", "full", "adversarial", "none"},
        "cycle": _PROFILE_CYCLES,
        "recommended_cycle": _PROFILE_CYCLES,
    }
    for campo, permitidos in campos_soltos.items():
        if campo not in fit:
            continue
        valor = fit.get(campo)
        if valor not in permitidos:
            errors.append(f"fit.{campo}: {valor!r} (esperava: {', '.join(sorted(permitidos))})")
    if "phase_set" in fit:
        errors.extend(_validate_phase_set(fit.get("phase_set"), str(fit.get("cycle") or "")))
    change = fit.get("change")
    if isinstance(change, dict) and change.get("risk_waived") not in (None, []):
        # R14-5: renúncia malformada não renuncia nada (fail-safe), mas calada
        # ela faria o guard recusar sem que o autor soubesse por quê.
        waived = change.get("risk_waived")
        itens = waived if isinstance(waived, list) else [waived]
        if len(risk_waivers(waived)) != len(itens):
            errors.append(
                "fit.change.risk_waived: esperava lista de {flag, reason} com flag em "
                f"{', '.join(sorted(HIGH_RISK_FLAGS))} e reason não vazio"
            )
    return errors


def _load_task_or_exit(path: Path, *, view: _TaskView | None = None) -> dict[str, Any]:
    """Lê a tarefa e, se solicitado pelo modo, valida seus campos estruturais."""
    try:
        data = _deserialize(path.read_text(encoding="utf-8"))
        erros = _validate_fit_fields(data)
        if erros:
            raise ValueError("; ".join(erros))
        if view is not None:
            _validate_task_view(data, view)
        return data
    except (ValueError, OSError) as exc:
        print(f"⚠  {path.name}: {exc}")
        _registra_json(error=f"{path.name}: {exc}")
        sys.exit(1)


def _ext() -> str:
    return ".yaml" if _HAS_YAML else ".json"


def _detect_cov_source() -> str | list[str]:
    """Detecta o(s) pacote(s) fonte de coverage a partir de pyproject.toml.

    Lê `[tool.coverage.run] source` e retorna o primeiro item quando há um
    só, ou a lista completa quando há vários — o `--cov` do pytest-cov aceita
    múltiplas fontes via flags repetidas, e medir apenas a primeira (como
    antes) reportava um gate baseado num subconjunto do que o projeto
    declarou.

    Sem `source` mas com `include`, devolve "." (A16): é a forma de deixar o
    filtro do próprio projeto definir a superfície, exatamente como o
    `--cov` sem valor. Antes caía no fallback "src" e media menos do que o
    projeto gateia. Sem configuração de coverage nenhuma, o fallback "src"
    continua valendo.
    """
    pyproject = _cwd() / "pyproject.toml"
    if pyproject.exists():
        try:
            import tomllib

            text = pyproject.read_text(encoding="utf-8")
            config = tomllib.loads(text)
            run_cfg = config.get("tool", {}).get("coverage", {}).get("run", {})
            sources = run_cfg.get("source", [])
            if isinstance(sources, str):
                return sources
            if len(sources) == 1:
                return sources[0]
            if sources:
                return list(sources)
            # A16: projeto que declara `include` e não `source` — o caso deste
            # repositório — era medido só em `src`, e o número do CLI (97,0%)
            # não era o do gate do projeto (95,0% sobre src + scripts + eval).
            # `source` recusa caminho de arquivo (CR-006/S4 foi exatamente
            # isso), então o equivalente fiel é deixar a config do próprio
            # projeto filtrar: `--cov=.`, o mesmo que o `make test` faz com
            # `--cov` sem valor.
            if run_cfg.get("include"):
                return "."
        except (tomllib.TOMLDecodeError, OSError, UnicodeDecodeError) as exc:
            # CR-009/S4: pyproject malformado ou ilegível não pode ser
            # engolido em silêncio — o --cov rodaria contra um source que o
            # projeto não declarou. Avisa e degrada para o fallback.
            logging.warning("pyproject.toml ilegível (%s); usando 'src' como fallback", exc)
    return "src"


def _is_invalid_task_name(task: str) -> bool:
    """Predicado de nome de tarefa, compartilhado entre CLI (--task/--init/...)
    e o prompt interativo de _pick_task — um único lugar para a regra em si.

    Rejeita, além de path traversal: espaços em branco (que produziriam
    `.kata/my task.yaml`), nomes iniciados por ponto (arquivo oculto, e
    cobre "." e "..") e nomes que já trazem a extensão de serialização
    (`--init foo.yaml` produziria `.kata/foo.yaml.yaml`, porque _task_path
    concatena a extensão).

    Ambas as extensões são rejeitadas sempre, e não só a de _ext(): amarrar a
    regra ao formato ativo fazia `--init foo.yaml` passar quando PyYAML está
    ausente, criando `.kata/foo.yaml.json`. Nome de tarefa é escolha do
    usuário e não deve depender de qual biblioteca está instalada.

    K-16: "check-only" também é rejeitado — o VERIFY usa o nome da tarefa
    como magic string para pular a confirmação do critério de sucesso
    (task == "check-only"); uma tarefa legítima com esse nome teria o
    sucesso assumido silenciosamente, a classe de "sucesso afirmado sem
    confirmação" que o audit caça.
    """
    if not task or not task.strip():
        return True
    if _TASK_WHITESPACE.search(task):
        return True
    if task.startswith("."):
        return True
    if task.endswith(_SERIALIZATION_EXTS):
        return True
    if task == "config" or task == "check-only":
        return True
    return "/" in task or "\\" in task or ".." in task


def _validate_task_name(task: str) -> None:
    """Impede path traversal via nome de tarefa (--task/--init/--judge/--report).

    Sem isso, um nome como '../../etc/foo' escreve/lê fora de .kata/, já que
    _task_path só concatena o nome ao diretório sem checar separadores.
    """
    if _is_invalid_task_name(task):
        print(
            f"⚠  Nome de tarefa inválido: '{task}'. "
            "Não pode ser vazio, conter espaços, começar com '.', "
            f"terminar em {' ou '.join(_SERIALIZATION_EXTS)}, "
            "nem ser 'config', 'check-only' ou conter '/', '\\' ou '..'."
        )
        sys.exit(1)


def _task_path(task: str) -> Path:
    _validate_task_name(task)
    return _kata_dir() / f"{task}{_ext()}"


def _detect_task_from_branch() -> str | None:
    """Detecta o nome da tarefa a partir do branch git atual."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=_cwd(),
        )
        branch = result.stdout.strip()
        if branch and branch != "HEAD":
            return branch.replace("/", "-").replace("_", "-")
    except subprocess.CalledProcessError:
        pass
    return None


def _pick_task() -> str:
    """Escolhe a tarefa interativamente (branch, menu existente, ou nova).

    Sem terminal não há como perguntar: inventar um nome faz duas execuções
    compartilharem o mesmo registro de fases — a segunda herda o que a primeira
    gravou (revisão completa 2026-10, M4). Exige `--task` e sai 2, o mesmo
    código que o argparse usa para argumento inválido.
    """
    if not sys.stdin.isatty():
        print(
            "❌ sem terminal, informe a tarefa: `kata --task <nome>`.\n"
            "   Sem isso o kata usaria um registro compartilhado e duas execuções\n"
            "   passariam a herdar as fases uma da outra."
        )
        sys.exit(2)
    branch_task = _detect_task_from_branch()
    existing = sorted(p.stem for p in _kata_dir().glob(f"*{_ext()}") if p.stem != "config")
    if branch_task and branch_task in existing:
        return branch_task
    if existing:
        print("Tarefas existentes em .kata/:")
        for i, name in enumerate(existing, 1):
            print(f"  {i}. {name}")
        print(f"  {len(existing) + 1}. [Nova tarefa]")
        choice = _ask_text("\nEscolha (número ou nome): ")
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(existing):
                return existing[idx]
        elif choice in existing:
            return choice
    name = _ask_text("Nome da tarefa: ").replace(" ", "-") or "untitled"
    if _is_invalid_task_name(name):
        print("⚠  Nome de tarefa inválido. Usando 'untitled'")
        return "untitled"
    return name


def _resolve_task_or_suggest(task: str) -> Path | None:
    """Resolve o caminho da task ou imprime mensagem específica e retorna None.

    CR-004 (S1): três call sites (--report, --judge, --audit) caíam na mesma
    mensagem vaga "não encontrado. Execute o ciclo primeiro" para casos
    distintos. Esta função distingue:

      a) repo sem nenhuma task em .kata/  → sugere `kata --init <nome>`
      b) há tasks mas `task` (vindo de _pick_task ou --task) não bate       →
         lista as existentes
      c) a task existe mas o YAML não (improvável; corrida)                  →
         mensagem original

    Retorna o Path se a task existe, None se não existe (já tendo imprimido
    a mensagem de erro adequada). O caller decide se faz sys.exit(1).
    """
    path = _task_path(task)
    if path.exists():
        return path
    existentes = sorted(p.stem for p in _kata_dir().glob(f"*{_ext()}") if p.stem != "config")
    if not existentes:
        print(f"⚠  Nenhuma tarefa em {_kata_dir()}. Rode `kata --init <nome>` primeiro.")
        return None
    print(f"⚠  {path.name} não encontrado. Tarefas existentes em {_kata_dir()}:")
    for i, name in enumerate(existentes, 1):
        print(f"  {i}. {name}")
    print("Rode `kata --task <nome>`, ou crie uma nova com `kata --init <nome>`.")
    return None


def _run_git(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    """Executa um comando git capturando saída, com defaults sobrescreíveis.

    Nome distinto de kata.verify._run de propósito: são helpers diferentes,
    com assinaturas diferentes, e judge.py importa o de verify. Dois `_run`
    homônimos no mesmo projeto é convite a erro de manutenção.

    Defaults (capture_output, text, cwd) podem ser sobrescritos via kwargs
    sem causar colisão de argumentos.
    """
    defaults: dict[str, Any] = {"capture_output": True, "text": True, "cwd": _cwd()}
    defaults.update(kwargs)
    return subprocess.run(cmd, **defaults)


def _changed_paths() -> list[str]:
    """Arquivos que a tarefa alterou, segundo o git.

    Delega para `kata.verify.changed_files`, a mesma função que o JUDGE usa
    para conferir escopo: enquanto eram duas implementações, uma olhava a
    árvore de trabalho e a outra `base..approved_commit`, e uma tarefa
    retomada depois do commit era declarada numa janela e auditada em outra
    (revisão completa 2026-10, B5). O nome fica porque é o ponto de patch dos
    testes e o vocabulário do CLI.
    """
    return changed_files()


def _confirm(prompt: str, default: bool = True) -> bool:
    if not sys.stdin.isatty():
        return default
    opts = " [S/n]" if default else " [s/N]"
    try:
        answer = input(f"{prompt}{opts}: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
    if not answer:
        return default
    return answer in ("s", "sim", "y", "yes")


def _ask_text(prompt: str, default: str = "") -> str:
    """Pergunta em texto livre tratando EOF/Ctrl-C (K-17).

    Os input() crus das fases (rota, THINK, INTENT, TWIN, observações)
    morriam com traceback em Ctrl-D — _confirm já tratava, os demais não.
    EOF/Ctrl-C devolve o default (ou ""), nunca traceback.
    """
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        return default


# ── step implementations ────────────────────────────────────────────────


def _resolve_trusted_base(ref: str) -> str | None:
    """merge-base entre a base confiável e o HEAD, ou None.

    A ref resolver não basta: é o merge-base que vira o piso do JUDGE. Num
    clone raso (o default do actions/checkout) ou numa história sem
    ancestral comum ele falha, e o juiz cairia de volta na janela do YAML.
    """
    result = _run_git(["git", "merge-base", ref, "HEAD"])
    sha = result.stdout.strip()
    return sha if result.returncode == 0 and sha else None


def _git_ancestral(ancestral: str, descendente: str) -> bool:
    """`ancestral` é ancestral de `descendente` no histórico atual?"""
    return _run_git(["git", "merge-base", "--is-ancestor", ancestral, descendente]).returncode == 0


def _stamp_approved_commit(task: str, commit: str | None = None) -> int:
    """Grava em `approved_commit` o commit que encerra o trabalho da tarefa.

    O VERIFY aprova sobre a árvore de trabalho, antes do commit — e ali
    `approved_commit` não pode ser gravado: teto igual ao piso é janela de
    diff vazia (artigo JSERD §6.4). Sem carimbo depois do commit, o JUDGE
    difa `base..HEAD` e conta o trabalho da task seguinte como escopo não
    declarado (P-1) — toda task aprovada vira REFUTED assim que a próxima é
    commitada.

    As checagens são as mesmas que o juiz faz no teto (K-04): resolver, ser
    ancestral do HEAD e descendente do piso. Carimbar um commit invertido
    criaria exatamente a janela vazia que o §6.4 fecha.
    """
    caminho = _task_path(task)
    if not caminho.exists():
        print(f"⚠  tarefa não encontrada: {caminho}")
        return 1
    data = _load_task_or_exit(caminho)

    if data.get("status") != "approved":
        print(f"⚠  {task}: status {data.get('status')!r} — só tarefa aprovada recebe carimbo")
        return 1

    base = str(data.get("base_commit") or "")
    if not base:
        print(f"⚠  {task}: sem base_commit — não há janela para fechar")
        return 1

    pedido = commit or "HEAD"
    resolvido = _run_git(["git", "rev-parse", "--verify", "--quiet", f"{pedido}^{{commit}}"])
    sha = resolvido.stdout.strip()
    if resolvido.returncode != 0 or not sha:
        print(f"⚠  {task}: commit '{pedido}' não resolve no histórico")
        return 1

    if not _git_ancestral(base, sha):
        print(f"⚠  {task}: {pedido} é anterior ao base_commit {base[:7]} — janela invertida")
        return 1
    if not _git_ancestral(sha, "HEAD"):
        print(f"⚠  {task}: {pedido} não é ancestral do HEAD atual")
        return 1

    data["approved_commit"] = sha
    _save_task(caminho, data)
    print(f"✅  {task}: approved_commit = {sha[:7]} (janela {base[:7]}..{sha[:7]})")
    return 0


def _avisa_ancora_ausente(task: str, motivo: str) -> None:
    """Diz que o baseline desta tarefa não tem registro independente no Git.

    Silêncio aqui é caro: o `--judge` devolve UNVERIFIABLE e o usuário não tem
    como saber que a causa é o arquivo, não a verificação. Não criamos a âncora
    neste ponto de propósito — ela seria criada depois do trabalho, e uma
    âncora tardia prova menos que a ausência dela.
    """
    print(
        f"  ⚠  baseline sem âncora Git ({motivo}): o JUDGE só vai poder dizer "
        f"UNVERIFIABLE para '{task}'.\n"
        "     A âncora é o registro independente do piso; sem ela o juiz depende "
        "só do YAML.\n"
        "     Tarefas criadas com `kata --init` ganham âncora automaticamente."
    )


def _capture_base_commit(data: dict[str, Any], task: str | None = None) -> dict[str, Any]:
    """Registra o HEAD do git no início da tarefa, uma única vez.

    O JUDGE usa esse commit como ponto de comparação. Sem ele, o JUDGE só
    enxerga o diff não commitado (unstaged/staged) e fica cego assim que
    a tarefa é commitada — exatamente o estado de uma tarefa "concluída",
    que é o caso que o JUDGE existe para verificar.
    """
    if data.get("base_commit"):
        # B1 (revisão 2026-10-30): o retorno antecipado é o caminho de toda
        # tarefa escrita à mão — o YAML já traz `base_commit`, então a âncora
        # `refs/kata/base/<hash>` nunca nasce e o juiz fica sem o único
        # registro independente do piso. Medido: `kata-agile` (YAML à mão)
        # saiu UNVERIFIABLE e `release-0-9-1` (base capturado pelo CLI) saiu
        # VERIFIED, na mesma sessão.
        if task and _read_baseline_ref(task, cwd=_cwd()) is None:
            _avisa_ancora_ausente(task, "o YAML já declara base_commit")
        return data
    result = _run_git(["git", "rev-parse", "HEAD"])
    sha = result.stdout.strip()
    if result.returncode == 0 and sha:
        data["base_commit"] = sha
        if task and not record_baseline_ref(task, sha, cwd=_cwd()):
            _avisa_ancora_ausente(task, "não foi possível gravar a ref")
    return data


def _avisa_domain_desconhecido(data: dict[str, Any]) -> None:
    """Avisa quando a tarefa declara um domínio sem adapter conhecido.

    O orquestrador só carrega adapters por nome `kata-<domínio>`; um valor
    fora da lista (typo, domínio futuro) roda o ciclo inteiro sem o adapter,
    em silêncio — exatamente o modo de falha que a Fase 0.5 manda não
    improvisar (R10-21). Aviso, não erro: o ciclo continua em `coding`.
    """
    domain = data.get("domain", "coding")
    if domain == "coding":
        return
    adapters = {d.removeprefix("kata-") for d in DOMAIN_SKILLS}
    if domain not in adapters:
        conhecidos = ", ".join(sorted(adapters | {"coding"}))
        print(
            f"  ⚠  Domínio '{domain}' não tem adapter conhecido "
            f"(disponíveis: {conhecidos}) — o ciclo roda sem ele."
        )


def _secao(data: dict[str, Any], nome: str) -> dict[str, Any]:
    """Seção da tarefa em forma de mapa, ou {} se ausente ou não-mapa.

    K-11: YAML escrito à mão pode ter `fit: true`, `verify: "x"`, etc. As
    fases do ciclo morriam com AttributeError (mesma classe que o R11-1
    fechou para --audit/--judge). O que não pôde ser lido vira seção
    vazia — a fase re-pergunta ou aplica o default, nunca traceback.
    """
    secao = data.get(nome)
    if isinstance(secao, dict):
        return secao
    return {}


def _fit_template() -> dict[str, Any]:
    """Bloco `fit` canônico, compartilhado pelo --init e pelo _step_fit.

    Os campos de contexto/perfil são preenchidos pelo P1; o P0-3 garante
    que o schema já os conheça, para que a rota não seja uma decisão
    invisível. Tarefas antigas continuam válidas: o código lê só as chaves
    que conhece e o template novo é aditivo.
    """
    return {
        "trivial": False,
        "trivial_kind": "",
        "route": "code-loop",
        "reason": "",
        "answered": False,
        "skipped": False,
        "project": {
            "profile": "",
            "prod_loc": None,
            "prod_files": None,
            "test_files": None,
            "stacks": [],
            "verification": "",
            "gate": None,
            "commands_declared": None,
        },
        "change": {
            "files": None,
            "lines": None,
            "modules": None,
            "risk_flags": [],
            "risk_waived": [],
            "band": "",
            "lines_metric": "",
        },
        "task_profile": {
            "kind": "",
            "domain": "",
            "novelty": "",
            "coupling": "",
            "criticality": "",
        },
        "quality_bar": "",
        "acceptance_signal": "",
        "confidence": "",
        "verification_depth": "",
        "phase_set": [],
        "cycle": "",
        "recommended_cycle": "",
        "recommended_reason": "",
        "route_policy_version": "1",
    }


def _merge_project_context(fit_data: dict[str, Any], project: dict[str, Any]) -> None:
    """Incorpora o perfil medido sem apagar campos que o usuário já preencheu."""
    atual = fit_data.get("project")
    if not isinstance(atual, dict):
        atual = {}
    atual.update(project)
    fit_data["project"] = atual


def _recommend_cycle(
    projeto: dict[str, Any],
    change: dict[str, Any],
    risk_flags: list[str],
    trivial: bool,
    domain: str,
) -> tuple[str, str]:
    """Recomenda um ciclo a partir de contexto, mudança e risco.

    A recomendação é dado, não ação: o usuário escolhe `cycle`; a divergência
    fica registrada em `recommended_cycle`/`cycle`. O audit denuncia a rota
    abaixo da recomendação.
    """
    band = str(change.get("band") or "")
    profile = str(projeto.get("profile") or "")
    verification = str(projeto.get("verification") or "")

    if set(risk_flags) & HIGH_RISK_FLAGS:
        return (
            "full",
            f"risco estrutural ({', '.join(sorted(set(risk_flags) & HIGH_RISK_FLAGS))}) "
            "força o ciclo completo",
        )
    if verification in {"none", "observational"} and band in {"S", "M", "L", "XL"}:
        return (
            "plan-first",
            f"verificação {verification or 'ausente'} não dá sinal objetivo; planeje antes",
        )
    if band == "XL":
        return "plan-first", "mudança XL; planeje e decomponha antes de executar"
    if band == "L":
        if profile in {"L", "XL"}:
            return "plan-first", f"mudança L em projeto {profile}; planeje antes"
        return "full", "mudança L; o ciclo completo é o piso"
    if band == "M":
        if profile == "XL":
            return "plan-first", "mudança M em projeto XL; planeje antes"
        return "full", "mudança M exige ciclo completo"
    if band == "S":
        return "agile", "mudança S cabe no kata-agile"
    if band == "T":
        if not trivial:
            return "agile", "diff T, mas o gate trivial foi recusado"
        if profile == "XL":
            return "agile", "projeto XL; mesmo trivial pede contexto declarado"
        if domain == "docs":
            return "trivial", "mudança T em documentação"
        return "trivial", "mudança T; o triviality gate cobre"
    return "", "sem diff medido"


def _merge_task_profile(
    fit_data: dict[str, Any],
    data: dict[str, Any],
    files: list[str],
    risk_flags: list[str],
    project: dict[str, Any],
) -> None:
    """Preenche o perfil da tarefa com defaults conservadores.

    O usuário/agente pode sobrescrever qualquer campo; o default existe para
    o FIT não produzir um bloco vazio. `kind: docs` é inferido quando todos
    os arquivos alterados são documentação; sem diff, o default é `feature`.
    """
    perfil = fit_data.get("task_profile")
    if not isinstance(perfil, dict):
        perfil = {}
    docs = {".md", ".rst", ".txt"}
    if not perfil.get("kind"):
        if files and all(Path(path).suffix.lower() in docs for path in files):
            perfil["kind"] = "docs"
        else:
            perfil["kind"] = "feature"
    if not perfil.get("domain"):
        perfil["domain"] = str(data.get("domain") or "coding")
    if not perfil.get("novelty"):
        perfil["novelty"] = "medium"
    if not perfil.get("coupling"):
        perfil["coupling"] = "module" if project.get("profile") in {"L", "XL"} else "local"
    if not perfil.get("criticality"):
        perfil["criticality"] = "high" if set(risk_flags) & HIGH_RISK_FLAGS else "normal"
    if not fit_data.get("confidence"):
        fit_data["confidence"] = "medium"
    if set(risk_flags) & HIGH_RISK_FLAGS:
        fit_data["quality_bar"] = "gate+judge"
    fit_data["task_profile"] = perfil


def _cycle_for_route(route: str, trivial: bool) -> str:
    """Mapeia a rota do FIT para o valor gravado em `fit.cycle`.

    Só o code-loop tem a variante trivial; uma rota de planejamento,
    diagnóstico ou pesquisa continua sendo ela mesma mesmo quando o diff é
    pequeno.
    """
    if route != "code-loop":
        return route
    return "trivial" if trivial else "full"


def _fit_contract(cycle: str) -> dict[str, Any]:
    """Defaults do contrato de aceitação e escalonamento para um ciclo.

    A rota barata roda primeiro. `acceptance_signal` diz o que autoriza
    parar; `verification_depth` diz o quanto verificar; `phase_set` registra
    os fragmentos que o ciclo realmente percorre. A decisão de escalar
    continua sendo por sinal observado (VERIFY falhou, diff acima do limite,
    risco), não por "o agente achou complexo".
    """
    if cycle == "trivial":
        return {
            "quality_bar": "observational",
            "acceptance_signal": "smoke",
            "verification_depth": "smoke",
            "phase_set": ["fit", "verify", "report"],
        }
    if cycle in {"full", "agile"}:
        return {
            "quality_bar": "gate",
            "acceptance_signal": "verify-task",
            "verification_depth": "full" if cycle == "full" else "targeted",
            "phase_set": (
                [
                    "fit",
                    "think",
                    "simplify",
                    "intent",
                    "surgical",
                    "verify",
                    "twins",
                    "artifact",
                    "report",
                ]
                if cycle == "full"
                else ["fit", "think", "declare", "verify", "report"]
            ),
        }
    if cycle in {"plan-first", "question", "research"}:
        return {
            "quality_bar": "manual",
            "acceptance_signal": "none",
            "verification_depth": "none",
            "phase_set": ["fit", "think"],
        }
    if cycle == "inference":
        return {
            "quality_bar": "manual",
            "acceptance_signal": "none",
            "verification_depth": "none",
            "phase_set": ["fit"],
        }
    return {}


def _step_fit(task: str, data: dict[str, Any]) -> dict[str, Any]:
    """Fase 0: FIT — triviality gate + classificação da tarefa antes do THINK.

    Inspirado no fit gate do fable-method (think → act → prove → grow)
    e no Karpathy Development Cycle.
    """
    fit = _secao(data, "fit")
    if fit.get("answered"):
        print("(fit gate já respondido)")
        return data

    try:
        projeto = project_profile()
    except OSError:
        projeto = {}

    if not sys.stdin.isatty():
        print("(modo não-interativo — assumindo code-loop)")
        # `skipped`, não `answered`: nenhum humano respondeu nada aqui. Marcar
        # como respondido fazia esta fase ser saltada para sempre, inclusive
        # num ciclo interativo posterior na mesma tarefa.
        fit_data = _fit_template()
        fit_data.update(fit)
        _merge_project_context(fit_data, projeto)
        _merge_task_profile(fit_data, data, [], [], projeto)
        fit_data.update(
            {
                "trivial": False,
                "trivial_kind": "",
                "route": "code-loop",
                # pt-BR e com o significado certo: a razão não é "modo
                # não-interativo", é que ninguém classificou. `skipped`/`answered`
                # dizem o resto (revisão completa 2026-10, M5).
                "reason": "rota não classificada — modo não-interativo",
                "answered": False,
                "skipped": True,
                # Nenhuma rota foi escolhida; não fingir um ciclo.
                "cycle": "",
                "recommended_cycle": "",
            }
        )
        data["fit"] = fit_data
        return data

    _print_header("0. FIT — Classificação da tarefa")

    files, lines, saem = diff_stats_detail(
        base=str(data.get("base_commit") or "") or None, task=task
    )
    trivial = is_trivial(files, lines)

    print(f"  diff: {len(files)} arquivo(s), {lines} linha(s) alteradas")
    for linha in _neighbor_lines(neighbor_notes(saem)):
        print(f"  ↳ {linha}")
    if trivial:
        print("  ↳ tarefa parece trivial (<=1 arquivo, <10 linhas)")
        trivial = _confirm(
            "  A mudança não altera comportamento e não exige pesquisa?",
            default=False,
        )
        if not trivial:
            print("  ↳ gates completos serão mantidos por segurança")
    else:
        print("  ↳ tarefa não-trivial")

    flags_detectados = detect_risk_flags(files)
    change_anterior = _secao(fit, "change")
    flags_anteriores = change_anterior.get("risk_flags")
    change_preview = {
        "files": len(files),
        "lines": lines,
        "band": classify_change(len(files), lines),
        "risk_flags": sorted(
            set(flags_detectados)
            | (set(flags_anteriores) if isinstance(flags_anteriores, list) else set())
        ),
        "risk_waived": change_anterior.get("risk_waived"),
    }
    recomendado, motivo = _recommend_cycle(
        projeto,
        change_preview,
        effective_risk_flags(change_preview),
        trivial,
        str(data.get("domain") or "coding"),
    )
    if recomendado:
        print(f"  ↳ recomendação: {recomendado} — {motivo}")

    print()
    print("  Rotas disponíveis:")
    print("    [1] code-loop   — ciclo completo (THINK → SIMPLIFY → SURGICAL → VERIFY)")
    print("    [2] plan-first  — só planejamento (para e entrega um plano)")
    print("    [3] question    — só diagnóstico, sem alterar código")
    print("    [4] research    — precisa pesquisar antes de agir")
    print("    [5] inference   — baseado só em inferência (baixa confiança)")

    choice = _ask_text("\n  Rota escolhida [1]: ") or "1"
    route_map = {
        "1": "code-loop",
        "2": "plan-first",
        "3": "question",
        "4": "research",
        "5": "inference",
    }
    # B7 (revisão completa 2026-10): entrada fora de 1-5 caía calada em
    # code-loop — o ciclo mais caro, escolhido por engano de digitação. Uma
    # segunda chance; persistindo, registra `inference` (baixa confiança), que
    # é o que de fato aconteceu.
    if choice not in route_map:
        print(f"  ↳ rota '{choice}' não reconhecida — use 1 a 5")
        choice = _ask_text("  Rota escolhida [1]: ") or "1"
    if choice in route_map:
        route = route_map[choice]
        reason = _ask_text("  Justificativa breve (opcional): ")
    else:
        route = "inference"
        reason = f"rota '{choice}' não reconhecida — registrada como inferência de baixa confiança"

    # `answered` fecha o guard no topo desta função: sem gravá-la, FIT
    # repergunta a cada retomada da tarefa. think e intent já gravavam a sua.
    cycle = _cycle_for_route(route, trivial)
    existing_kind = str(fit.get("trivial_kind") or "")
    trivial_kind = (
        # R14-9: só a tarefa trivial carrega `trivial_kind`; um "strict" antigo
        # numa tarefa que deixou de ser trivial confundia report e replay.
        (existing_kind if existing_kind in {"strict", "borda"} else "strict") if trivial else ""
    )
    fit_data = _fit_template()
    fit_data.update(fit)
    _merge_project_context(fit_data, projeto)
    change = fit_data.get("change")
    if not isinstance(change, dict):
        change = {}
    existentes = change.get("risk_flags")
    risk_flags = set(existentes) if isinstance(existentes, list) else set()
    risk_flags |= set(flags_detectados)
    change.update(
        {
            "files": len(files),
            "lines": lines,
            "lines_metric": LINES_METRIC,
            "band": classify_change(len(files), lines),
            "risk_flags": sorted(risk_flags),
        }
    )
    if saem:
        change["neighbor_subtracted"] = neighbor_notes(saem)
    else:
        change.pop("neighbor_subtracted", None)
    fit_data["change"] = change
    for chave, valor in _fit_contract(cycle).items():
        if not fit_data.get(chave):
            fit_data[chave] = valor
    _merge_task_profile(fit_data, data, files, effective_risk_flags(change), projeto)
    fit_data.update(
        {
            "trivial": trivial,
            "trivial_kind": trivial_kind,
            "route": route,
            "reason": reason or f"Rota {choice} escolhida pelo usuário",
            "answered": True,
            "skipped": False,
            "cycle": cycle,
            "recommended_cycle": recomendado,
            "recommended_reason": motivo,
        }
    )
    data["fit"] = fit_data
    return data


def _step_think(task: str, data: dict[str, Any]) -> dict[str, Any]:
    """Fase 1: THINK — declarar assumptions antes de codar.

    O parâmetro `task` é mantido por simetria com as demais fases e para
    identificação no YAML, mas não é usado na lógica desta fase.
    """
    _print_header("1. THINK — Antes de codificar, declare suas assumptions")
    think = data.get("think", {})
    if think.get("answered"):
        print("(já respondido — recarregue para reabrir)")
        return data

    if not sys.stdin.isatty():
        print("(modo não-interativo — pulando THINK)")
        # `skipped`, não `answered`: nenhum humano respondeu nada aqui. Marcar
        # como respondido fazia esta fase ser saltada para sempre, inclusive
        # num ciclo interativo posterior na mesma tarefa.
        data["think"] = {
            "problem": "",
            "assumptions": [],
            "alternatives": [],
            "unknowns": "",
            "answered": False,
            "skipped": True,
        }
        data["done"] = ""
        return data

    print("Pergunte-se:")
    problem = _ask_text("  Qual o problema exato que estou resolvendo? ")
    assumptions_raw = _ask_text("  Quais assumptions estou fazendo? (separadas por ;) ")
    alternatives_raw = _ask_text("  Quais alternativas considerei? (separadas por ;) ")
    unknowns = _ask_text("  O que NÃO sei? (preciso perguntar antes?) ")
    # Fable Step 1: definir "pronto" ANTES da evidência, com verificação
    # nomeada ("done = este teste passa, o build fica verde, esta página
    # renderiza"). O VERIFY confronta este critério declarado com o resultado
    # final — sem isso, o critério só existe depois que tudo já foi feito.
    done = _ask_text("  O que é 'pronto'? (critério de sucesso + como vou verificar) ")

    data["think"] = {
        "problem": problem,
        "assumptions": [a.strip() for a in assumptions_raw.split(";") if a.strip()],
        "alternatives": [a.strip() for a in alternatives_raw.split(";") if a.strip()],
        "unknowns": unknowns,
        "answered": True,
    }
    data["done"] = done
    data["status"] = "think-complete"
    return data


def _step_simplify(task: str, data: dict[str, Any]) -> dict[str, Any]:
    """Fase 2: SIMPLIFY — o código é mínimo?

    O parâmetro `task` é mantido por simetria com as demais fases e para
    identificação no YAML, mas não é usado na lógica desta fase.
    """
    _print_header("2. SIMPLIFY — O código é mínimo?")

    # K-12: guard de retomada, no mesmo contrato de FIT/THINK/INTENT/TWIN.
    # Antes, SIMPLIFY e SURGICAL re-perguntavam tudo a cada retomada de
    # tarefa rejeitada enquanto as irmãs pulavam — e o `answered: True`
    # gravado era dead code para o ciclo (só o audit o lia).
    if _secao(data, "simplify").get("answered"):
        print("(simplify já respondido)")
        return data

    if not sys.stdin.isatty():
        print("(modo não-interativo — pulando SIMPLIFY)")
        # `skipped`, não `answered`: nenhum humano respondeu nada aqui. Marcar
        # como respondido fazia a fase ser saltada para sempre, inclusive num
        # ciclo interativo posterior na mesma tarefa (mesmo padrão do R7-1
        # para FIT/THINK/INTENT).
        data["simplify"] = {
            "minimum_code": True,
            "no_single_use_abstractions": True,
            "no_speculative_config": True,
            "answered": False,
            "skipped": True,
        }
        return data

    # Mostra diff stat
    has_changes = False
    result = _run_git(["git", "diff", "HEAD", "--stat"])
    if result.returncode == 0 and result.stdout.strip():
        print("git diff --stat:")
        print(result.stdout)
        has_changes = True
    elif result.returncode != 0:
        result = _run_git(["git", "diff", "--stat"])
        if result.stdout.strip():
            print("git diff --stat:")
            print(result.stdout)
            has_changes = True
    if not has_changes:
        result = _run_git(["git", "diff", "--cached", "--stat"])
        if result.stdout.strip():
            print("git diff --cached --stat (staged):")
            print(result.stdout)
            has_changes = True

    # Arquivos novos não aparecem em nenhum `git diff`. Sem listá-los, uma
    # tarefa que só cria arquivos passava por SIMPLIFY sem uma pergunta
    # sequer, e o YAML registrava o checklist como aprovado.
    novos, linhas_novas = untracked_stats()
    if novos:
        print(f"arquivos novos (untracked) — {linhas_novas} linha(s):")
        for f in novos:
            print(f"  {f}")
        print()
        has_changes = True

    if not has_changes:
        print("(nenhuma alteração detectada — pulando confirmações)")

    simplify = _secao(data, "simplify")
    if has_changes:
        simplify["minimum_code"] = _confirm("  O código mínimo resolve o problema?")
        simplify["no_single_use_abstractions"] = _confirm(
            "  Código livre de abstrações para uso único?", default=True
        )
        simplify["no_speculative_config"] = _confirm(
            "  Código livre de configurabilidade não solicitada?", default=True
        )
        notes = _ask_text("  Observações (opcional): ")
        if notes:
            simplify["notes"] = notes
    else:
        simplify["minimum_code"] = True
        simplify["no_single_use_abstractions"] = True
        simplify["no_speculative_config"] = True
    # Interativo: alguém respondeu — o audit pode graduar como followed.
    simplify["answered"] = True
    simplify["skipped"] = False
    data["simplify"] = simplify
    return data


def _step_intent(task: str, data: dict[str, Any]) -> dict[str, Any]:
    """Fase 2.5: INTENT — verificar intenção antes de mudar comportamento.

    Inspirado no intent gate do fable-method: antes de qualquer mudança
    de comportamento, registrar o que o código faz, o que o teste espera,
    e o que a especificação diz.
    """
    intent = _secao(data, "intent")
    if intent.get("answered"):
        print("(intent gate já respondido)")
        return data

    if not sys.stdin.isatty():
        print("(modo não-interativo — assumindo intenção alinhada)")
        # `skipped`, não `answered`: nenhum humano respondeu nada aqui. Marcar
        # como respondido fazia esta fase ser saltada para sempre, inclusive
        # num ciclo interativo posterior na mesma tarefa.
        data["intent"] = {
            "code_does": "",
            "check_expects": "",
            "spec_says": "",
            "all_agree": True,
            "answered": False,
            "skipped": True,
        }
        return data

    _print_header("2.5 INTENT — Antes de mudar, verifique a intenção")

    print("  Se esta tarefa muda comportamento, responda:")
    code_does = _ask_text("  O que o código FAZ hoje? ")
    check_expects = _ask_text("  O que o teste/check ESPERA? ")
    spec_says = _ask_text("  O que a especificação/README DIZ? ")

    all_agree = _confirm("  Código, teste e especificação concordam?", default=True)
    if not all_agree:
        print("  ⚠  Conflito detectado! A ordem de autoridade é:")
        print("     declaração do usuário > spec > testes > código")
        resolve = _ask_text("  Como resolver o conflito? ")
    else:
        resolve = ""

    data["intent"] = {
        "code_does": code_does,
        "check_expects": check_expects,
        "spec_says": spec_says,
        "all_agree": all_agree,
        "conflict_resolution": resolve,
        "answered": True,
    }
    return data


def _step_surgical(task: str, data: dict[str, Any]) -> dict[str, Any]:
    """Fase 3: SURGICAL — cada linha toca só o necessário.

    O parâmetro `task` é mantido por simetria com as demais fases e para
    identificação no YAML, mas não é usado na lógica desta fase.
    """
    _print_header("3. SURGICAL — Cada linha toca só o necessário")
    change = _refresh_fit_change(data, task)
    if change:
        print(
            f"  ↳ diff atual: {change.get('files')} arquivo(s), "
            f"{change.get('lines')} linha(s) — faixa {change.get('band')}"
        )
    escalacao = _escalation_guard(data)
    if escalacao:
        print(f"  ⚠ {escalacao}")

    # K-12: guard de retomada (mesmo contrato de FIT/THINK/INTENT/TWIN).
    if _secao(data, "surgical").get("answered"):
        print("(surgical já respondido)")
        return data

    if not sys.stdin.isatty():
        print("(modo não-interativo — pulando SURGICAL)")
        data["surgical"] = {
            "files": [],
            "removed_imports_clean": True,
            "answered": False,
            "skipped": True,
        }
        return data

    files = _changed_paths()

    surgical = _secao(data, "surgical")
    file_checks: list[dict[str, Any]] = []

    if files:
        print("Arquivos alterados:")
        for f in files:
            necessary = _confirm(f"  {f} — necessário para esta tarefa?", default=True)
            file_checks.append({"path": f, "necessary": necessary})
        surgical["removed_imports_clean"] = _confirm(
            "  Imports removidos são só os que sua mudança tornou inúteis?"
        )
    else:
        print("(nenhum arquivo alterado detectado — pulando confirmações)")
        surgical["removed_imports_clean"] = True

    surgical["files"] = file_checks
    # Interativo: alguém respondeu — o audit pode graduar como followed.
    surgical["answered"] = True
    surgical["skipped"] = False
    data["surgical"] = surgical
    return data


# Saída que só aparece quando a ferramenta do papel não está no interpretador:
# o módulo não existe, ou o pytest existe mas não conhece `--cov` (falta o
# pytest-cov). Os dois são problema de instalação, não de código.
_FERRAMENTA_AUSENTE = re.compile(
    r"No module named (?P<modulo>ruff|pytest_cov|pytest)\b|unrecognized arguments: --cov"
)
_PACOTE_DO_MODULO = {"ruff": "ruff", "pytest": "pytest", "pytest_cov": "pytest-cov"}


def _dica_ferramentas_ausentes(results: dict[str, Any]) -> None:
    """Diz como instalar o que faltou, em vez de só reprovar (custo de adoção).

    Quem instala com `pipx install kata-dev` num projeto sem `.venv` recebia
    `❌ não executado — No module named ruff` em todos os papéis e nenhuma
    pista de que o problema era o ambiente, não o código. A recomendação é
    sempre o trio do perfil Python: cada papel escolhe o interpretador pelo
    que ele importa, então um `.venv` com só parte das ferramentas faz o
    papel restante cair no Python do kata — instalar só o que a mensagem
    acusou levaria a uma segunda rodada com outra ausência.
    """
    faltando: list[str] = []
    for result in results.values():
        for m in _FERRAMENTA_AUSENTE.finditer(result.output or ""):
            pacote = _PACOTE_DO_MODULO[m.group("modulo")] if m.group("modulo") else "pytest-cov"
            if pacote not in faltando:
                faltando.append(pacote)
    if not faltando:
        return
    trio = "ruff pytest pytest-cov"
    print(f"\n💡 Ferramenta(s) de verificação não encontrada(s): {', '.join(faltando)}.")
    print("   O kata usa o Python do projeto (.venv/ ou venv/) para cada papel cuja")
    print("   ferramenta ele importa; senão, o próprio Python do kata. Escolha um caminho:")
    print(f"   • no projeto:      python -m venv .venv && .venv/bin/pip install {trio}")
    print(f"     (Windows:        .venv\\Scripts\\pip install {trio})")
    print(f"   • no kata (pipx):  pipx inject kata-dev {trio}")
    print("   • outro stack:     `kata --init-config` propõe .kata/config.yaml pelo")
    print("                      manifesto (package.json, go.mod, Cargo.toml)")


def _init_config() -> int:
    """Escreve `.kata/config.yaml` proposto pelo manifesto. Devolve o exit code."""
    destino = _kata_dir() / "config.yaml"
    if destino.exists():
        print(f"  ⚠  {destino} já existe — nada foi alterado.")
        print("     Para gerar de novo, mova o arquivo atual para outro nome e rode outra vez.")
        return 1
    try:
        proposta = detecta(_cwd())
    except SemProposta as exc:
        print(f"  ❌ {exc}")
        return 1
    if not proposta.comandos:
        print(f"  ✅ projeto {proposta.stack}: os defaults (ruff, pytest, pytest-cov) já valem.")
        print("     Nada foi escrito; rode `kata --check-only`.")
        return 0
    texto = renderiza(proposta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    try:
        load_verify_config(_cwd())
    except ConfigError as exc:
        # Um config que o próprio kata recusa não pode ficar no disco.
        destino.unlink()
        print(f"  ❌ config gerado é inválido e foi removido: {exc}")
        return 1
    print(f"  ✅ projeto {proposta.stack}: {destino} criado\n")
    for linha in texto.splitlines():
        print(f"     {linha}")
    print("\n     Revise os comandos e rode `kata --check-only`.")
    return 0


def _neighbor_lines(subtracted: list[dict[str, str]]) -> list[str]:
    """Linhas impressas para cada arquivo que a medida tirou da janela (R15-1)."""
    return [
        f"subtraído da medida: {item['path']} — commit {item['commit']} "
        f"carimbado por {item['task']}"
        for item in subtracted
    ]


def _refresh_fit_change(data: dict[str, Any], task: str | None = None) -> dict[str, Any]:
    """Recalcula `fit.change` com o diff real e atualiza a recomendação.

    Chamado no SURGICAL e antes do VERIFY. O diff do FIT inicial não existe
    ou é menor que o final; sem esta segunda medição, a rota curta podia
    terminar muito acima do limite que a autorizou. Devolve o bloco `change`
    atualizado; tarefa sem `fit` (ou sem diff) fica como está.

    `task` é o stem do arquivo da tarefa — a chave dos carimbos. Sem ele,
    nada é subtraído da janela (medir a mais é o lado seguro).
    """
    fit = _secao(data, "fit")
    if not fit:
        return {}
    try:
        # R14-1: a janela é base_commit..worktree, a mesma do juiz. Contra
        # HEAD, um commit antes do VERIFY zerava a medição e desligava o guard.
        # R15-1: o trabalho carimbado por tarefas vizinhas sai da janela.
        files, lines, saem = diff_stats_detail(
            base=str(data.get("base_commit") or "") or None, task=task
        )
    except OSError:
        return _secao(fit, "change")
    risk = set(detect_risk_flags(files))
    change = _secao(fit, "change")
    existentes = change.get("risk_flags")
    if isinstance(existentes, list):
        risk |= set(existentes)
    faixa = classify_change(len(files), lines)
    change.update(
        {
            "files": len(files),
            "lines": lines,
            # R15-7: a régua da 0.20 (adições + remoções); a 0.19 gravava só
            # adições sem dizer. Quem compara números entre versões lê isto.
            "lines_metric": LINES_METRIC,
            "band": faixa,
            "risk_flags": sorted(risk),
        }
    )
    # R15-1: subtração nunca é calada — gravada e impressa (A24).
    if saem:
        change["neighbor_subtracted"] = neighbor_notes(saem)
        for linha in _neighbor_lines(change["neighbor_subtracted"]):
            print(f"  ↳ {linha}")
    else:
        change.pop("neighbor_subtracted", None)
    fit["change"] = change
    recomendado, motivo = _recommend_cycle(
        _secao(fit, "project"),
        change,
        effective_risk_flags(change),
        fit.get("trivial") is True,
        str(_secao(fit, "task_profile").get("domain") or data.get("domain") or "coding"),
    )
    fit["recommended_cycle"] = recomendado
    fit["recommended_reason"] = motivo
    data["fit"] = fit
    return change


def _escalation_guard(data: dict[str, Any]) -> str | None:
    """Impede que uma rota curta valide um diff que já passou do limite.

    A faixa é a mesma de P0-1 (5 arquivos/200 linhas para C-S). O SURGICAL e
    o VERIFY recalculam o diff; se ele cresceu, a tarefa precisa do ciclo
    completo, não de uma verificação curta.
    """
    fit = _secao(data, "fit")
    cycle = str(fit.get("cycle") or ("trivial" if fit.get("trivial") is True else ""))
    band = str(_secao(fit, "change").get("band") or "")
    if cycle == "trivial" and band in {"S", "M", "L", "XL"}:
        # R14-3: `trivial_kind: borda` com `fit.reason` admite a faixa S — a
        # mesma regra do JUDGE (sizing.trivial_admits). Antes o guard recusava
        # exatamente o que kata-fit manda gravar e o migrador grava.
        kind = str(fit.get("trivial_kind") or "strict")
        if trivial_admits(kind, band, str(fit.get("reason") or "")):
            return None
        if kind == "borda" and band == "S":
            return "trivialidade borda na faixa S exige fit.reason; justifique ou use o kata-agile"
        limite = "da borda (faixa S)" if kind == "borda" else "do trivial"
        return f"diff faixa {band} passou {limite}; use o kata-agile ou o ciclo completo"
    if cycle == "agile" and band in {"M", "L", "XL"}:
        return f"diff faixa {band} passou do limite C-S; use o ciclo completo"
    return None


def _depth_and_roles(data: dict[str, Any]) -> tuple[str, set[str]]:
    """Profundidade de verificação e papéis que ela executa.

    smoke = lint; targeted = lint + typecheck + teste; full/adversarial =
    todos. Risco estrutural promove a profundidade para adversarial: um
    diff pequeno em auth/schema/deploy/API não pode ser validado só pelo
    lint ou por um subconjunto de testes.
    """
    fit = _secao(data, "fit")
    depth = str(fit.get("verification_depth") or "full")
    if set(effective_risk_flags(_secao(fit, "change"))) & HIGH_RISK_FLAGS:
        depth = "adversarial"
        fit["verification_depth"] = depth
        fit["quality_bar"] = "gate+judge"
        data["fit"] = fit
    if depth == "smoke":
        return depth, {"ruff"}
    if depth == "targeted":
        return depth, {"ruff", "typecheck", "pytest"}
    if depth == "adversarial":
        return depth, {"ruff", "typecheck", "pytest", "coverage"}
    return "full", {"ruff", "typecheck", "pytest", "coverage"}


def _smoke_roles(config: VerifyConfig | None) -> set[str]:
    """O check mais barato que o projeto de fato tem: lint → typecheck → teste.

    R14-6: smoke era sempre {ruff}. Num perfil `declared` sem `lint` (o que
    `--init-config` gera para Rust: só `cargo test`), nenhum comando rodava e
    a rota trivial era recusada sem motivo visível. No perfil python o lint
    tem default, então nada muda ali.
    """
    cfg = config or VerifyConfig()
    if cfg.profile == "python" or cfg.lint is not None:
        return {"ruff"}
    if cfg.typecheck is not None:
        return {"typecheck"}
    if cfg.test is not None:
        return {"pytest"}
    if cfg.coverage is not None and cfg.coverage_runs_tests:
        return {"pytest", "coverage"}
    return set()


def _risk_guard(data: dict[str, Any]) -> str | None:
    """Bloqueia VERIFY de uma rota curta quando há risco estrutural.

    AUTH e risco não são médias com o tamanho: um arquivo em auth, migração,
    deploy ou contrato de API não pode ser validado por um ciclo trivial ou
    agile. A mensagem diz qual flag disparou e qual ciclo foi usado.
    """
    fit = _secao(data, "fit")
    change = _secao(fit, "change")
    # R14-5: flag renunciada com motivo não bloqueia — mas é dita em voz alta.
    for flag, motivo in risk_waivers(change.get("risk_waived")).items():
        if flag in (change.get("risk_flags") or []):
            print(f"  ⚠  risco {flag} renunciado: {motivo}")
    flags = effective_risk_flags(change)
    cycle = str(fit.get("cycle") or ("trivial" if fit.get("trivial") is True else ""))
    if risk_requires_full(flags, cycle):
        disparadas = ", ".join(sorted(set(flags)))
        return (
            f"risco estrutural ({disparadas}) exige ciclo completo; "
            f"a tarefa está roteada como {cycle}"
        )
    return None


def _profile(task: str | None = None) -> int:
    """Mostra o perfil do projeto e, se houver diff, a recomendação de rota.

    Com `--task`, mede a janela da tarefa (`base_commit..worktree`, a mesma do
    FIT/VERIFY/JUDGE) e lê dela domínio, trivialidade e renúncias de risco.
    Tarefa já carimbada (`approved_commit` resolve) é medida na janela fechada
    `base_commit..approved_commit` — o que o juiz julga — e não soma o que veio
    depois (R15-4). Arquivos de vizinhas carimbadas saem, com ressalva (R15-1).
    Sem `--task`, o diff contra HEAD: depois de um commit ele fica vazio e a
    recomendação some — que era o único modo antes.
    """
    projeto = project_profile(use_cache=False)
    data: dict[str, Any] = {}
    base: str | None = None
    if task:
        path = _task_path(task)
        if not path.exists():
            print(f"⚠  tarefa '{task}' não existe: {path}")
            _registra_json(task=task, error="tarefa não encontrada")
            return 1
        data = _load_task_or_exit(path)
        base = str(data.get("base_commit") or "") or None
        if base and not _commit_exists(base):
            # diff_stats cairia calado para HEAD; o cabeçalho diria a janela errada.
            print(
                f"  ⚠  base_commit {base[:7]} não resolve neste repositório — medindo contra HEAD"
            )
            base = None
    fit = _secao(data, "fit")
    teto = str(data.get("approved_commit") or "") or None
    fechada = None
    if base and teto and _commit_exists(teto):
        fechada = window_stats_detail(base, teto, task=task)
        if fechada is None:
            print(
                f"  ⚠  janela {base[:7]}..{teto[:7]} não é medível (rebase?) — "
                "medindo até a árvore de trabalho"
            )
    saem: dict[str, tuple[str, str]] = {}
    try:
        if fechada is not None:
            files, lines, saem = fechada
        else:
            teto = None
            files, lines, saem = diff_stats_detail(base=base, task=task)
    except OSError:
        files, lines = [], 0
    subtraidos = neighbor_notes(saem)
    tem_diff = bool(files) or lines > 0
    if tem_diff:
        change = {
            "files": len(files),
            "lines": lines,
            "band": classify_change(len(files), lines),
            "risk_flags": sorted(
                set(detect_risk_flags(files)) | set(_secao(fit, "change").get("risk_flags") or [])
            ),
            "risk_waived": _secao(fit, "change").get("risk_waived") or [],
        }
        trivial = fit.get("trivial") is True if task else is_trivial(files, lines)
        recomendado, motivo = _recommend_cycle(
            projeto,
            change,
            effective_risk_flags(change),
            trivial,
            str(data.get("domain") or "coding"),
        )
    else:
        change = {"files": 0, "lines": 0, "band": "", "risk_flags": []}
        recomendado, motivo = "", "sem diff medido — a recomendação depende da mudança"

    stacks = projeto.get("stacks") or []
    gate = projeto.get("gate")
    comandos = (
        "com comandos declarados" if projeto.get("commands_declared") else "defaults/observação"
    )
    print(f"  Caminho: {Path.cwd()}")
    if task:
        if base and teto:
            janela = f"fechada {base[:7]}..{teto[:7]}"
        elif base:
            janela = f"{base[:7]}..worktree"
        else:
            janela = "HEAD (sem base_commit utilizável)"
        print(f"  Tarefa: {task} — janela {janela}")
    print(
        f"  Faixa: {projeto.get('profile') or '?'} "
        f"({projeto.get('prod_loc', '?')} linhas, "
        f"{projeto.get('prod_files', '?')} arquivos de produção)"
    )
    print(f"  Testes: {projeto.get('test_files', '?')} arquivo(s)")
    print(f"  Stacks: {', '.join(stacks) if stacks else '—'}")
    gate_txt = f"{gate:g}%" if isinstance(gate, (int, float)) else "não declarado"
    print(f"  Verificação: {projeto.get('verification') or '?'} ({comandos}; gate {gate_txt})")
    if tem_diff:
        print(
            f"  Diff atual: {change['files']} arquivo(s), {change['lines']} linha(s) "
            f"— faixa {change['band']}"
        )
        for linha in _neighbor_lines(subtraidos):
            print(f"    ↳ {linha}")
        print(f"  Recomendação: {recomendado or '?'} — {motivo}")
    else:
        print("  Diff atual: nenhum")
        print(f"  Recomendação: {motivo}")
    _registra_json(
        project=projeto,
        change=change,
        recommended_cycle=recomendado,
        recommended_reason=motivo,
        task=task,
        window_base=base,
        window_end=teto or ("worktree" if task else None),
        neighbor_subtracted=subtraidos,
    )
    return 0


def _step_verify(
    task: str,
    data: dict[str, Any],
    ruff_paths: list[str] | None = None,
    test_paths: list[str] | None = None,
    ignore: list[str] | None = None,
    cov_source: str | list[str] = "src",
    gate: float = 70.0,
    config: VerifyConfig | None = None,
    criterion_met: bool | None = None,
    path: Path | None = None,
) -> dict[str, Any]:
    """Fase 4: GOAL-DRIVEN — verificação de qualidade (lint + teste + coverage).

    Com `path`, grava `verify.started_at` na tarefa ANTES de rodar (R13-4): um
    host que mata o processo por timeout deixava a tarefa sem rastro nenhum de
    que o VERIFY começou, e o agente tendia a repetir ou transcrever à mão.
    `started_at` sem `ran_at` posterior é a marca da interrupção.
    """
    _print_header("4. GOAL-DRIVEN — Verificação de qualidade")
    _refresh_fit_change(data, task)
    motivos = [motivo for motivo in (_escalation_guard(data), _risk_guard(data)) if motivo]
    if motivos:
        for motivo in motivos:
            print(f"  ❌ {motivo}")
        agora = datetime.now(UTC).isoformat(timespec="seconds")
        verify = dict(_secao(data, "verify"))
        verify["started_at"] = agora
        verify["ran_at"] = agora
        verify["success_criteria_met"] = False
        data["verify"] = verify
        data["status"] = "rejected"
        if path is not None:
            _save_task(path, data)
        return data

    depth, roles = _depth_and_roles(data)
    if depth == "smoke":
        roles = _smoke_roles(config)
    print(f"  (profundidade: {depth})")
    if depth == "adversarial":
        print("  (risco alto: rode `kata --judge` depois da aprovação)")

    # Parte do verify existente (ex.: attempts de uma execução anterior) para
    # que o contador de tentativas sobreviva entre retomadas da tarefa.
    # K-11: seção não-mapa (YAML à mão) vira {} — nunca AttributeError.
    verify: dict[str, Any] = dict(_secao(data, "verify"))
    verify["started_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    if path is not None:
        _save_task(path, {**data, "verify": verify})

    def anuncia(papel: str) -> None:
        # A saída dos checks é capturada; sem isto, uma suíte longa é minutos
        # de terminal parado, indistinguível de processo travado.
        print(f"  ⏳ rodando {COMMAND_LABELS[papel]}…", flush=True)

    results = run_all(
        ruff_paths=ruff_paths,
        test_paths=test_paths,
        ignore=ignore,
        cov_source=cov_source,
        gate=gate,
        config=config,
        ao_iniciar=anuncia,
        roles=roles,
    )

    all_ok = bool(results) and all(result.ok for result in results.values())
    if not results:
        # R14-6: nenhum papel aplicável — antes era REJEITADO sem um ❌ sequer.
        print(
            f"\n  ❌ nenhuma verificação executada na profundidade {depth}: o projeto não "
            "declara comando para os papéis dela. Declare-os em .kata/config.yaml "
            "(`kata --init-config`) ou use outra profundidade."
        )
    verify["coverage_pct"] = None
    verify.pop("coverage_pattern_used", None)
    for key, field in VERIFY_FIELDS.items():
        result = results.get(key)
        # Não herda sucesso de um papel removido desde o último VERIFY.
        if result is None:
            verify.pop(field, None)
            continue
        verify[field] = result.ok
        label = result.details.get("command", COMMAND_LABELS[key])
        message = "limpo" if key == "ruff" else "passou"
        if key == "coverage":
            coverage = result.details.get("coverage_pct")
            verify["coverage_pct"] = coverage
            verify["coverage_pattern_used"] = result.details.get("pattern")
            label = f"coverage (gate ≥ {gate:g}%)"
            if coverage is not None:
                message = f"passou ({coverage:.1f}%)"
        print(f"\n▶ {label}")
        if result.ok:
            print(f"  ✅ {message}")
        else:
            print("  ❌ falhou — saída:" if result.executed else "  ❌ não executado — motivo:")
            for line in result.output.splitlines():
                print(f"     {line}")

    _dica_ferramentas_ausentes(results)

    # ── evidência da execução ──
    # O que rodou, com que gate e quando. Antes o YAML guardava só
    # `coverage_pass`/`coverage_pct`: aprovar com `--gate 38` e com `--gate 5`
    # produzia arquivos indistinguíveis, e o juiz reexecutava com o gate
    # resolvido na hora dele. O relatório do Fable Step 6 pede os comandos
    # executados; eles passam a estar no arquivo, não só no terminal.
    verify["gate_used"] = gate if "coverage" in results else None
    verify["commands"] = {
        COMMAND_LABELS[chave]: results[chave].details.get("command", "")
        for chave in COMMAND_LABELS
        if chave in results and results[chave].executed and results[chave].details.get("command")
    }
    verify["command_argv"] = {
        COMMAND_LABELS[key]: list(result.argv)
        for key, result in results.items()
        if result.executed and result.argv
    }
    verify["ran_at"] = datetime.now(UTC).isoformat(timespec="seconds")

    # ── success criteria ──
    print("\n▶ Critério de sucesso da tarefa")
    # Fable Step 1: o critério foi declarado no THINK, antes da evidência.
    # O VERIFY confronta o declarado com o resultado final em vez de apenas
    # perguntar "está satisfeito?" a um critério que só existe agora.
    done = data.get("done", "")
    if done:
        print(f"  (declarado no THINK: {done})")
    if criterion_met is not None:
        # `--verify-task`: quem afirmou foi o usuário, por `--criterion-met`,
        # depois de ver o critério declarado. Não há pergunta aqui para não
        # transformar o gate de um ciclo curto em mais uma ida-e-volta.
        success_met = criterion_met
        print(f"  (critério afirmado: {'satisfeito' if success_met else 'não satisfeito'})")
        if success_met and not str(done).strip():
            # Aprovar sem `done` produziria um `approved` que o report
            # classifica como INCONSISTENTE (consistency_failures). Melhor
            # dizer isso agora, com o gate na mão, do que no fim do ciclo.
            print("  ⚠  'done' não declarado no THINK — o critério não tem o que confrontar")
            success_met = False
    elif task == "check-only":
        success_met = True
        print("  (modo check-only — assumido satisfeito)")
    else:
        success_met = _confirm("  O critério de sucesso da tarefa está satisfeito?")
    verify["success_criteria_met"] = success_met
    if not success_met:
        all_ok = False

    # Hard bound (Fable Step 5): contador de tentativas FALHAS de verificação
    # persistido na tarefa. Após MAX_VERIFY_ATTEMPTS falhas, o ciclo devolve
    # a tarefa ao usuário com o que foi tentado, o output real e a hipótese
    # atual — não fica repetindo o mesmo fix-verify indefinidamente.
    # K-11: attempts não-numérico (YAML à mão) não pode derrubar o ciclo.
    try:
        attempts_base = int(verify.get("attempts") or 0)
    except (TypeError, ValueError):
        attempts_base = 0
    # K-13: o contador mede FALHAS, não execuções. Antes, toda execução
    # incrementava e o relatório dizia "N tentativa(s) falharam" quando uma
    # tinha passado — tarefa aprovada (1) + 2 falhas disparava hand_back
    # com apenas 2 falhas reais.
    if not all_ok:
        attempts = attempts_base + 1
    else:
        attempts = attempts_base
    verify["attempts"] = attempts
    verify["hand_back"] = not all_ok and attempts >= MAX_VERIFY_ATTEMPTS
    if verify["hand_back"]:
        print(
            f"  ⚠  {attempts} tentativas de verificação falharam — devolvendo a tarefa ao usuário."
        )

    data["verify"] = verify
    data["status"] = "approved" if all_ok else "rejected"
    # S5: qual kata produziu esta evidência. Sem isto, um veredito emitido por
    # uma versão instalada não pode ser confrontado com o código-fonte que o
    # reexecuta — a diferença só aparecia como divergência inexplicada entre
    # duas auditorias do mesmo commit.
    data["kata_version"] = __version__
    if all_ok:
        # R14: approved_commit marca o FIM do trabalho da tarefa — o HEAD no
        # momento da aprovação. O JUDGE diffa base_commit..approved_commit
        # (em vez de base_commit..HEAD), então arquivos alterados por tasks
        # POSTERIORES não contam como "não declarados" para esta.
        #
        # Com o HEAD ainda no base_commit a mudança não está em commit nenhum:
        # gravar o HEAD daria teto == piso, uma janela de diff vazia que o
        # JUDGE não tem como inspecionar (artigo JSERD §6.4). Sem teto, o
        # juiz difa contra a árvore de trabalho enquanto nada for commitado.
        result = _run_git(["git", "rev-parse", "HEAD"])
        sha = result.stdout.strip()
        base = data.get("base_commit")
        mesmo_que_base = (
            bool(base)
            and _run_git(["git", "rev-parse", "--verify", str(base)]).stdout.strip() == sha
        )
        if result.returncode == 0 and sha and not mesmo_que_base:
            data["approved_commit"] = sha
        elif task != "check-only":
            # A17: aprovar antes de commitar é o fluxo normal, e nesse
            # instante o teto não pode ser gravado. Sem este aviso ninguém
            # descobre o `--stamp`, e a task vira REFUTED quando a próxima
            # entra no histórico (P-1).
            print(
                "  ⚠ approved_commit não gravado: o HEAD ainda é o base_commit.\n"
                f"     Depois do commit, rode `kata --stamp {task}` para fechar a janela do juiz."
            )

    # Resumo
    print()
    # R13-9: a caixa literal tinha larguras contadas à mão e não fechava.
    if all_ok:
        _print_header(" ✅  KATA CYCLE — APROVADO")
    else:
        _print_header(" ❌  KATA CYCLE — REJEITADO\n    Corrija os problemas e rode novamente.")

    return data


def _step_twin(task: str, data: dict[str, Any]) -> dict[str, Any]:
    """Fase pós-VERIFY: TWIN CHECK — busca automática de padrão recorrente.

    Inspirado no twin check do fable-method: quando um defeito é corrigido,
    busca o mesmo padrão no projeto inteiro para evitar recorrências.
    """
    if data.get("status") != "approved":
        return data

    twins = _secao(data, "twins")
    if twins.get("searched"):
        return data

    intent = _secao(data, "intent")
    defect_fixed = not intent.get("all_agree", True) or _confirm(
        "  Um defeito foi corrigido? Deseja buscar padrão similar?", default=False
    )

    # `defect_fixed` é gravado porque é a única evidência de que um defeito
    # foi corrigido: sem ele, _detect_twins_owed não tem como distinguir uma
    # correção de defeito de uma tarefa aprovada qualquer.
    if not defect_fixed:
        data["twins"] = {
            "searched": False,
            "pattern": "",
            "result": "",
            "defect_fixed": False,
        }
        return data

    if not sys.stdin.isatty():
        # Mesmo contrato dos ramos de erro e padrão vazio (R10-13): nada foi
        # confirmado — `defect_fixed: True` aqui faria o audit graduar a
        # tarefa como faked por uma busca que ninguém pôde fazer.
        data["twins"] = {
            "searched": False,
            "pattern": "",
            "result": "",
            "defect_fixed": False,
        }
        return data

    _print_header("TWIN CHECK — Busca de padrão recorrente")

    pattern = _ask_text("  Padrão a buscar (regex): ")
    if not pattern:
        data["twins"] = {
            "searched": False,
            "pattern": "",
            "result": "",
            "defect_fixed": False,
        }
        return data

    print(f"\n  Buscando '{pattern}' no projeto...")
    search_result = search_pattern(pattern, cwd=_cwd())

    if search_result.error:
        print(f"  ❌ Busca inválida ou interrompida: {search_result.error}")
        # `defect_fixed` fica False: a busca falhou, nada foi confirmado.
        # Com True, o audit graduaria "faked" (defeito declarado corrigido
        # sem busca) por uma falha de ferramenta (R10-13).
        data["twins"] = {
            "pattern": pattern,
            "result": search_result.error,
            "searched": False,
            "defect_fixed": False,
            "matches_count": 0,
            "files_count": 0,
            "fix_applied": False,
        }
        return data

    if search_result.matches:
        print(f"\n  ✅ Encontrado em {search_result.total_files} arquivo(s):")
        for match in search_result.matches[:20]:
            print(f"     {match.file}:{match.line}  {match.content[:80]}")
        if len(search_result.matches) > 20:
            print(f"     ... e mais {len(search_result.matches) - 20} ocorrência(s)")
    else:
        print("  Nenhuma ocorrência encontrada.")

    fix_others = False
    if search_result.matches:
        fix_others = _confirm("  Corrigir as demais ocorrências agora?", default=False)
        if fix_others:
            print("  ⚠  O CLI não edita ocorrências; a correção não foi aplicada.")
            fix_others = False

    result_str = (
        f"{search_result.total_files} arquivo(s), {len(search_result.matches)} ocorrência(s)"
    )
    data["twins"] = {
        "pattern": pattern,
        "result": result_str,
        "searched": True,
        "defect_fixed": True,
        "matches_count": len(search_result.matches),
        "files_count": search_result.total_files,
        "fix_applied": fix_others,
    }
    return data


def _has_deploy_docs() -> bool:
    """Detecta se README menciona passos de deploy."""
    readme = _cwd() / "README.md"
    if not readme.exists():
        return False
    deploy_keywords = ["deploy", "docker", "push", "publish", "rollout", "release"]
    try:
        text = readme.read_text(encoding="utf-8").lower()
        return any(kw in text for kw in deploy_keywords)
    except (OSError, UnicodeDecodeError) as exc:
        # K-28: gêmeo do CR-009 — `except Exception` engolia bugs reais e
        # fazia a heurística de deploy falhar em silêncio. README ilegível
        # vira warning, não silêncio.
        logging.warning("README.md ilegível (%s); assumindo sem docs de deploy", exc)
        return False


_DOC_SUFFIXES = frozenset({".md", ".rst", ".txt"})


def _detect_intent_owed(data: dict[str, Any]) -> bool:
    """Detecta se INTENT line é devida (comportamento mudou).

    Devida quando pelo menos um arquivo alterado não é documentação. Antes
    bastava VERIFY ter rodado, o que tornava INTENT devida em toda tarefa —
    inclusive numa mudança só de docs, onde não há "o que o código FAZ" a
    declarar.

    A fonte preferida é surgical.files, porque SURGICAL é a fase que
    estabelece o que mudou. Mas em modo não-interativo SURGICAL grava uma
    lista vazia, e olhar só para ela fazia INTENT nunca ser devida em
    execuções headless — o caveat "INTENT não documentada" sumia
    justamente onde não há ninguém para notar a ausência. Sem declaração,
    cai para o git.
    """
    declared = [f.get("path") or f.get("file") for f in _secao(data, "surgical").get("files", [])]
    paths = [p for p in declared if p] or _changed_paths()
    return any(Path(p).suffix.lower() not in _DOC_SUFFIXES for p in paths)


def _detect_auth_owed(data: dict[str, Any]) -> bool:
    """Detecta se AUTH line é devida (ação irreversível realizada).

    Não há como inferir de forma confiável, só a partir do estado local do
    git, que uma ação irreversível (push, deploy, publish) foi tomada:
    commits locais não enviados ao remote são o estado normal e reversível
    de qualquer branch em progresso, não evidência de uma ação irreversível.
    Por isso a detecção depende de quem executou a ação (o agente ou o
    usuário) registrar `auth.action_taken` explicitamente.
    """
    auth = _secao(data, "auth")
    return bool(auth.get("action_taken"))


def _detect_pending_owed(data: dict[str, Any]) -> bool:
    """Detecta se PENDING line é devida (follow-up prescrito não tomado)."""
    # Heurística 1: README tem instruções de deploy e tarefa está aprovada
    if data.get("status") == "approved" and _has_deploy_docs():
        return True
    # Heurística 2: dados de pending já existentes
    pending = _secao(data, "pending")
    if pending.get("action"):
        return True
    return False


def _detect_twins_owed(data: dict[str, Any]) -> bool:
    """Detecta se TWINS line é devida (defeito corrigido, padrão pode se repetir).

    "Testes e coverage passaram" era um dos sinais, o que tornava TWINS
    devida em toda tarefa aprovada — passar nas verificações é o estado
    normal de uma tarefa concluída, não evidência de defeito corrigido.
    Sobram os sinais que de fato indicam correção de defeito.
    """
    # Sinal 1: intent registrou conflito código/teste/spec (resolvido ou não)
    intent = _secao(data, "intent")
    if intent.get("answered") and not intent.get("all_agree"):
        return True
    # Sinal 2: o TWIN CHECK registrou que um defeito foi corrigido
    twins = _secao(data, "twins")
    return bool(twins.get("defect_fixed") or twins.get("pattern"))


def _step_artifact(task: str, data: dict[str, Any], *, prompt: bool = True) -> dict[str, Any]:
    """Fase 4.5: ARTIFACT — verificar linhas devidas no relatório.

    Inspirado no artifact gate do fable-method: antes de finalizar, verificar
    se INTENT, AUTH, PENDING e TWINS estão presentes quando devidos.
    """
    _print_header("4.5 ARTIFACT — Verificação de linhas devidas")

    intent = _secao(data, "intent")

    # INTENT: devida se a tarefa alterou algum arquivo que não é documentação
    intent_owed = _detect_intent_owed(data)
    intent_present = bool(_format_intent_line(intent))

    # AUTH: devida se ação irreversível foi tomada
    auth_owed = _detect_auth_owed(data)
    auth_present = bool(_format_auth_line(_secao(data, "auth")))

    # PENDING: devida se docs prescrevem follow-up e não foi tomado
    pending_owed = _detect_pending_owed(data)
    pending_present = bool(_format_pending_line(_secao(data, "pending")))

    # TWINS: devida se defeito foi corrigido
    twins_owed = _detect_twins_owed(data)
    twins_present = bool(_format_twins_line(_secao(data, "twins")))

    checks: dict[str, Any] = {
        "intent_owed": intent_owed,
        "intent_present": intent_present,
        "auth_owed": auth_owed,
        "auth_present": auth_present,
        "pending_owed": pending_owed,
        "pending_present": pending_present,
        "twins_owed": twins_owed,
        "twins_present": twins_present,
    }

    missing = []
    if intent_owed and not intent_present:
        missing.append("INTENT: código/teste/spec não documentados")
    if auth_owed and not auth_present:
        missing.append("AUTH: ação externa sem autorização documentada")
    if pending_owed and not pending_present:
        missing.append("PENDING: follow-up não documentado")
    if twins_owed and not twins_present:
        missing.append("TWINS: busca de padrão recorrente não realizada")

    if missing:
        print("  ⚠  Linhas devidas ausentes:")
        for msg in missing:
            print(f"     • {msg}")
        if prompt and sys.stdin.isatty():
            print()
            for msg in missing:
                if msg.startswith("AUTH"):
                    action = _ask_text("  Ação realizada: ")
                    auth_line = _ask_text("  Citação exata da autorização: ")
                    data["auth"] = {
                        "action_taken": True,
                        "authorized": True,
                        "action": action,
                        "quote": auth_line,
                    }
                elif msg.startswith("PENDING"):
                    action = input("  Ação pendente: ").strip()
                    data["pending"] = {"action": action, "documented": True}
                elif msg.startswith("TWINS"):
                    pattern = input("  Padrão buscado: ").strip()
                    result = input("  Resultado: ").strip()
                    data["twins"] = {"pattern": pattern, "result": result, "searched": True}
                elif msg.startswith("INTENT"):
                    code = input("  O que o código FAZ hoje? ").strip()
                    check = input("  O que o teste/check ESPERA? ").strip()
                    spec = input("  O que a especificação DIZ? ").strip()
                    data["intent"] = {
                        "code_does": code,
                        "check_expects": check,
                        "spec_says": spec,
                        "all_agree": True,
                        "answered": True,
                    }

        # Recompute present flags after user input so YAML reflects reality.
        intent = _secao(data, "intent")
        checks["intent_present"] = bool(_format_intent_line(intent))
        checks["auth_present"] = bool(_format_auth_line(_secao(data, "auth")))
        checks["pending_present"] = bool(_format_pending_line(_secao(data, "pending")))
        checks["twins_present"] = bool(_format_twins_line(_secao(data, "twins")))
    else:
        print("  ✅ Todas as linhas devidas estão presentes")

    data["artifact"] = checks
    return data


def _detect_scratch_files() -> list[str]:
    """Detecta arquivos temporários/de lixo no diff.

    Usa is_debris_file (kata.judge) para que CLI e JUDGE apliquem a mesma
    regra. A cópia que existia aqui casava a substring "temp" e marcava
    `templates/`, `temperature.py` e `attempt_parser.py` como detrito.

    A lista vem de _changed_paths, que inclui untracked: detrito recém-criado
    e ainda não adicionado ao índice é justamente o caso mais comum.
    """
    return [f for f in _changed_paths() if is_debris_file(f)]


def _verify_interrompido(verify: dict[str, Any]) -> bool:
    """`started_at` posterior ao último `ran_at` (ou sem `ran_at`): VERIFY morto no meio.

    ISO 8601 em UTC com a mesma precisão ordena como texto.
    """
    inicio = verify.get("started_at")
    fim = verify.get("ran_at")
    if not isinstance(inicio, str) or not inicio:
        return False
    return not isinstance(fim, str) or not fim or inicio > fim


def _step_report(task: str, data: dict[str, Any]) -> None:
    """Fase 5: REPORT — relatório outcome-first.

    Inspirado no Step 6 do fable-method: primeira frase = resultado,
    detalhes depois, sem números de passo, com linhas INTENT/AUTH/PENDING/TWINS.
    """
    status = data.get("status", "unknown")
    falhas = consistency_failures(data)
    outcome = "inconsistent" if status == "approved" and falhas else status
    icon = "✅" if outcome == "approved" else "❌"
    verify = _secao(data, "verify")

    # Outcome first
    print()
    if outcome == "approved":
        print(f"{icon}  KATA CYCLE — APROVADO: critério de sucesso satisfeito")
    elif outcome == "rejected":
        print(f"{icon}  KATA CYCLE — REJEITADO: verifique os problemas abaixo")
    elif outcome == "inconsistent":
        print(f"{icon}  KATA CYCLE — INCONSISTENTE: status approved, mas " + "; ".join(falhas))
    else:
        print(f"  ⏳  Tarefa '{task}' está em andamento (status: {status})")
    # Vale para qualquer status: interrompido depois de um VERIFY anterior, o
    # status gravado ainda é o da execução velha.
    if _verify_interrompido(verify):
        print(
            f"  ⚠  VERIFY iniciado em {verify['started_at']} e não concluído — o processo "
            "foi interrompido (timeout do host?). Rode a verificação de novo; não transcreva."
        )
    if outcome not in ("approved", "rejected", "inconsistent"):
        return

    # O que foi feito
    intent = _secao(data, "intent")
    surgical = _secao(data, "surgical")
    think = data.get("think", {})

    print()
    domain = data.get("domain", "coding")
    if domain != "coding":
        print(f"  Domínio: {domain}")

    fit = _secao(data, "fit")
    ciclo = str(fit.get("cycle") or "")
    fases = fit.get("phase_set")
    if ciclo:
        recomendado = str(fit.get("recommended_cycle") or "")
        sufixo = f" (recomendado: {recomendado})" if recomendado and recomendado != ciclo else ""
        print(f"  Ciclo: {ciclo}{sufixo}")
    if isinstance(fases, list) and fases:
        print(f"  Fases: {' → '.join(str(fase) for fase in fases)}")
    for flag, motivo in risk_waivers(_secao(fit, "change").get("risk_waived")).items():
        print(f"  Risco renunciado: {flag} — {motivo}")
    subtraidos = _secao(fit, "change").get("neighbor_subtracted")
    if isinstance(subtraidos, list):
        itens = [
            i for i in subtraidos if isinstance(i, dict) and {"path", "commit", "task"} <= set(i)
        ]
        for linha in _neighbor_lines(itens):
            print(f"  Medida: {linha}")

    if think.get("problem"):
        print(f"  Problema: {think['problem']}")

    # Fable Step 1: o critério de sucesso declarado no THINK aparece no
    # relatório — o leitor vê o que era "pronto" e pode confrontar com o
    # resultado.
    done = data.get("done", "")
    if done:
        print(f"  Critério declarado: {done}")

    files = surgical.get("files", [])
    if files:
        # Aceita {"path": ...} e {"file": ...} — o schema do orquestrador
        # OpenCode grava "file"; o CLI esperava "path" e quebrava no NoneType.
        needed = [f.get("path") or f.get("file") for f in files if f.get("necessary")]
        needed = [f for f in needed if f]
        if needed:
            print(f"  Arquivos alterados: {', '.join(needed)}")

    # INTENT line
    intent_line = _format_intent_line(intent)
    if intent_line:
        print(f"  {intent_line}")

    # Verificações
    print()
    checks = []
    ruff = verify.get("ruff_clean")
    if ruff is not None:
        checks.append(
            f"  {'✅' if ruff else '❌'} {ROLE_LABELS['ruff']}: {'limpo' if ruff else 'com erros'}"
        )
    typecheck = verify.get("typecheck_clean")
    if typecheck is not None:
        estado = "passou" if typecheck else "falhou"
        checks.append(f"  {'✅' if typecheck else '❌'} typecheck {estado}")
    tests = verify.get("tests_pass")
    if tests is not None:
        checks.append(
            f"  {'✅' if tests else '❌'} {ROLE_LABELS['pytest']}: "
            f"{'passou' if tests else 'falhou'}"
        )
    cov = verify.get("coverage_pass")
    cov_pct = verify.get("coverage_pct")
    if cov is not None:
        label = f"  {'✅' if cov else '❌'} {ROLE_LABELS['coverage']}"
        if cov_pct is None:
            label += " sem medição"
        else:
            label += f" {cov_pct:.1f}% ({'passou' if cov else 'falhou'})"
        checks.append(label)
    success = verify.get("success_criteria_met")
    if success is not None:
        checks.append(f"  {'✅' if success else '❌'} critério de sucesso satisfeito")
    if checks:
        print("  Verificações:")
        for c in checks:
            print(c)

    # A6: evidência da execução. O VERIFY grava `ran_at`, `gate_used` e
    # `commands` desde 2026-10-28; até aqui só o YAML os mostrava, e quem lê o
    # relatório não tinha como saber qual régua produziu os números acima.
    comandos = verify.get("commands")
    gate_usado = verify.get("gate_used")
    ran_at = verify.get("ran_at")
    tem_evidencia = (
        (isinstance(comandos, dict) and bool(comandos))
        or (isinstance(gate_usado, (int, float)) and not isinstance(gate_usado, bool))
        or (isinstance(ran_at, str) and bool(ran_at))
    )
    if tem_evidencia:
        print()
        print("  Evidência:")
        if isinstance(ran_at, str) and ran_at:
            print(f"    executado em: {ran_at}")
        if isinstance(gate_usado, (int, float)) and not isinstance(gate_usado, bool):
            print(f"    gate: {gate_usado:g}%")
        if isinstance(comandos, dict):
            for papel in ("lint", "typecheck", "test", "coverage"):
                comando = comandos.get(papel)
                if isinstance(comando, str) and comando:
                    print(f"    {papel}: {comando}")

    # Caveats
    caveats: list[str] = []
    # A19: o aviso do carimbo mora no VERIFY — a fase que ninguém reabre depois
    # do commit. O relatório é o que se lê no handoff, e é aqui que a janela
    # aberta do juiz precisa aparecer, com o comando que a fecha.
    if data.get("status") == "approved" and task != "check-only":
        carimbo = data.get("approved_commit")
        if not (isinstance(carimbo, str) and carimbo.strip()):
            caveats.append(
                f"approved_commit não carimbado — depois do commit, rode `kata --stamp {task}` "
                "para fechar a janela do juiz (sem isso, a próxima task contamina esta)"
            )
    if outcome == "rejected":
        caveats.append("Ciclo rejeitado — problemas de qualidade pendentes")
    elif outcome == "inconsistent":
        caveats.append("Status inconsistente — approved sem critério de sucesso verificável")
    # Hard bound (Fable Step 5): estourado o limite de tentativas, o relatório
    # diz explicitamente que a tarefa foi devolvida ao usuário — com o que foi
    # tentado, o output real e a hipótese atual — em vez de um "rejeitado"
    # genérico que convida a mais um ciclo fix-verify.
    if verify.get("hand_back"):
        caveats.append(
            f"hand back: {verify.get('attempts', 0)} tentativa(s) de verificação "
            "falharam — devolvendo ao usuário com o que foi tentado, o output "
            "real e a hipótese atual"
        )
    # Fase preenchida com default em modo não-interativo não foi verificada por
    # ninguém. Um relatório que não diz isso apresenta como cumprido um gate
    # que só foi contornado. As cinco fases com default headless: FIT, THINK,
    # INTENT (R7-1) e SIMPLIFY, SURGICAL (R9-2).
    puladas = [
        nome.upper()
        for nome in ("fit", "think", "intent", "simplify", "surgical")
        if data.get(nome, {}).get("skipped")
    ]
    if puladas:
        caveats.append(
            f"{', '.join(puladas)} preenchida(s) com default em modo não-interativo — "
            "ninguém respondeu"
        )
    scratch = _detect_scratch_files()
    if scratch:
        caveats.append(f"Arquivos temporários detectados: {', '.join(scratch)}")
    artifact = _secao(data, "artifact")
    if artifact.get("intent_owed") and not artifact.get("intent_present"):
        caveats.append("INTENT não documentada — comportamento alterado sem registro de intenção")
    if artifact.get("auth_owed") and not artifact.get("auth_present"):
        caveats.append("AÇÃO EXTERNA sem autorização documentada (AUTH ausente)")
    if artifact.get("pending_owed") and not artifact.get("pending_present"):
        caveats.append("PENDING não documentada — follow-up prescrito sem registro")
    if artifact.get("twins_owed") and not artifact.get("twins_present"):
        caveats.append("TWINS não documentada — busca de recorrência ausente")

    if caveats:
        print()
        print("  Caveats:")
        for c in caveats:
            print(f"    ⚠ {c}")

    # Forced artifact lines
    lines: list[str] = []
    auth_line = _format_auth_line(_secao(data, "auth"))
    if auth_line:
        lines.append(auth_line)
    pending_line = _format_pending_line(_secao(data, "pending"))
    if pending_line:
        lines.append(pending_line)
    twins_line = _format_twins_line(_secao(data, "twins"))
    if twins_line:
        lines.append(twins_line)
    if lines:
        print()
        for line in lines:
            print(f"  {line}")

    print()
    print("─" * 58)


# ── init ────────────────────────────────────────────────────────────────


def _init_task(task: str) -> bool:
    """Cria template .kata/<task>.yaml para uma nova tarefa."""
    path = _task_path(task)
    if path.exists():
        print(f"⚠  {path} já existe. Use o modo interativo para continuar.")
        return False

    template: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "task": task,
        "status": "draft",
        "domain": "coding",
        # Fable Step 1: critério de sucesso declarado no THINK, antes da
        # evidência; exibido no VERIFY e no relatório.
        "done": "",
        # Versão do kata que produziu a evidência (S5).
        "kata_version": "",
        "fit": _fit_template(),
        "think": {
            "problem": "",
            "assumptions": [],
            "alternatives": [],
            "unknowns": "",
            "answered": False,
            "skipped": False,
        },
        "simplify": {
            "minimum_code": True,
            "no_single_use_abstractions": True,
            "no_speculative_config": True,
            "notes": "",
            "answered": False,
            "skipped": False,
        },
        "intent": {
            "code_does": "",
            "check_expects": "",
            "spec_says": "",
            "all_agree": True,
            "conflict_resolution": "",
            "answered": False,
            "skipped": False,
        },
        "surgical": {
            "files": [],
            "removed_imports_clean": True,
            "answered": False,
            "skipped": False,
        },
        "verify": {
            "ruff_clean": None,
            "typecheck_clean": None,
            "tests_pass": None,
            "coverage_pct": None,
            "coverage_pass": None,
            "success_criteria_met": None,
            # Fable Step 5: hard bounds. attempts conta execuções do VERIFY;
            # hand_back é true quando o limite foi estourado com falha e a
            # tarefa foi devolvida ao usuário.
            "attempts": 0,
            "hand_back": False,
            # Evidência da execução: gate em vigor, comandos que rodaram e
            # quando. Gravados pelo VERIFY; o JUDGE confronta o gate e a
            # versão antes de acreditar no resto.
            "gate_used": None,
            "commands": {},
            "command_argv": {},
            "coverage_pattern_used": None,
            "started_at": "",
            "ran_at": "",
        },
        "auth": {"action_taken": False, "authorized": False, "action": "", "quote": ""},
        "pending": {"action": "", "documented": False},
        "twins": {
            "searched": False,
            "pattern": "",
            "result": "",
            "defect_fixed": False,
            "matches_count": 0,
            "files_count": 0,
            "fix_applied": False,
        },
        "preflight": {"skills_missing": []},
        "artifact": {
            "intent_owed": False,
            "intent_present": False,
            "auth_owed": False,
            "auth_present": False,
            "pending_owed": False,
            "pending_present": False,
            "twins_owed": False,
            "twins_present": False,
        },
    }
    try:
        projeto = project_profile()
        _merge_project_context(template["fit"], projeto)
        _merge_task_profile(template["fit"], template, [], [], projeto)
    except OSError:
        pass
    template = _capture_base_commit(template, task=task)
    _save_task(path, template)
    print(f"✅  {path} criado.")
    return True


# ── saída ───────────────────────────────────────────────────────────────


def _saida_tolerante() -> None:
    """R13-2: troca por `?` o caractere que a codificação da saída não tem.

    Os frontends leem o kata por pipe, e no Windows o pipe usa a code page do
    locale (cp1252), que não tem os emojis do relatório. O primeiro `print`
    morria com `UnicodeEncodeError` e saía 1 — o mesmo código de REFUTED e de
    rejeição, então uma falha de exibição parecia fraude encontrada. Só o
    tratamento de erro muda: a codificação fica a do ambiente.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")


# ── audit ────────────────────────────────────────────────────────────────


# Risco concreto que cada fase faked/skipped cria, no estilo do
# `/fable-method audit` do The Fable Method: cada skip/fake nomeia o que
# deixou de ser observado e o que isso permite que aconteça.
# R13-7: a matriz de exclusões era escrita à mão, ~100 linhas de `if`, e cada
# modo novo pedia editar 6 a 8 delas. Medida antes da troca, ela se reduzia a
# três regras: os modos de ação se excluem dois a dois; `--task` só modifica
# alguns deles; e cinco flags só valem acompanhando um modo. A ordem decide
# qual par aparece na mensagem quando há mais de um.
_MODOS_DE_ACAO: tuple[str, ...] = (
    "doctor",
    "install",
    "uninstall",
    "verify_task",
    "artifact_task",
    "stamp",
    "init",
    "audit",
    "report",
    "judge",
    "plan",
    "check_only",
    "init_config",
    "profile",
)

# `--verify-task`, `--artifact-task` e `--stamp` já nomeiam a tarefa: `--task`
# junto seria uma segunda forma de dizer o mesmo, e as duas podem divergir
# (K-17). `--install`/`--uninstall`/`--doctor` são globais por frontend.
_ACEITAM_TASK: frozenset[str] = frozenset({"init", "audit", "report", "judge", "plan", "profile"})

_SO_COM: dict[str, str] = {
    "trusted_base": "judge",
    "require_verified": "judge",
    "criterion_met": "verify_task",
    "commit": "stamp",
    "force": "install",
}


# R13-6: os modos cujo resultado um agente lê para decidir o próximo passo.
_MODOS_COM_JSON: tuple[str, ...] = (
    "judge",
    "audit",
    "doctor",
    "verify_task",
    "check_only",
    "profile",
)

# Preenchido pelo modo em execução quando há `--json`; `None` fora dele.
_saida_json: dict[str, Any] | None = None


def _registra_json(**campos: Any) -> None:
    """Acrescenta campos ao objeto que `--json` imprime ao sair."""
    if _saida_json is not None:
        _saida_json.update(campos)


def _flag(destino: str) -> str:
    return "--" + destino.replace("_", "-")


def _valida_combinacoes(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Recusa combinação de modos sem sentido (exit 2, como o argparse)."""

    def presente(destino: str) -> bool:
        valor = getattr(args, destino)
        # --criterion-met/--no-criterion-met: False é escolha, só None é ausência.
        return valor is not None if destino == "criterion_met" else bool(valor)

    for destino, modo in _SO_COM.items():
        if presente(destino) and not presente(modo):
            parser.error(f"{_flag(destino)} só vale com {_flag(modo)}")

    if args.json and not any(presente(modo) for modo in _MODOS_COM_JSON):
        parser.error(
            "--json só vale com "
            + ", ".join(_flag(m) for m in _MODOS_COM_JSON[:-1])
            + f" ou {_flag(_MODOS_COM_JSON[-1])}"
        )

    ativos = [modo for modo in _MODOS_DE_ACAO if presente(modo)]
    if len(ativos) > 1:
        parser.error(f"{_flag(ativos[0])} é mutuamente exclusivo com {_flag(ativos[1])}")
    if args.task and ativos and ativos[0] not in _ACEITAM_TASK:
        parser.error(f"{_flag(ativos[0])} é mutuamente exclusivo com --task")

    # Sem `--criterion-met` e sem terminal, ninguém afirmou o critério: aprovar
    # aqui seria o "assumido satisfeito" do --check-only aplicado a uma tarefa
    # que declarou `done`. Falha de uso, não de verificação — antes de gastar
    # a execução do gate.
    if args.verify_task and args.criterion_met is None and not sys.stdin.isatty():
        parser.error(
            "--verify-task sem --criterion-met exige terminal para perguntar. "
            "Passe --criterion-met ou --no-criterion-met depois de confirmar com o usuário"
        )


def _build_parser() -> argparse.ArgumentParser:
    """Parser do CLI — separado de `main()` para testar as combinações sem executar."""
    parser = argparse.ArgumentParser(
        description="Kata (型) — Karpathy Development Cycle",
    )
    parser.add_argument("--version", action="version", version=f"kata {__version__}")
    parser.add_argument("--init", metavar="TASK", help="Cria checklist para nova tarefa")
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Roda só o passo 4 (lint + test + coverage)",
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Modo planejamento: executa THINK e para (não modifica código)",
    )
    parser.add_argument(
        "--verify-task",
        metavar="NAME",
        default=None,
        help=(
            "Roda só a verificação da tarefa --task NAME e grava o resultado nela. "
            "É o gate dos ciclos curtos: sem ele, quem não percorre as 9 fases teria "
            "de transcrever verify.* à mão"
        ),
    )
    parser.add_argument(
        "--artifact-task",
        metavar="NAME",
        default=None,
        help=(
            "Calcula as linhas devidas (INTENT/AUTH/PENDING/TWINS) da tarefa NAME e "
            "grava em artifact.*, sem perguntar mesmo em um terminal"
        ),
    )
    parser.add_argument(
        "--criterion-met",
        action=argparse.BooleanOptionalAction,
        default=None,
        help=(
            "Com --verify-task: afirma que o critério 'done' do THINK foi satisfeito "
            "(--no-criterion-met nega). Omitido, pergunta se houver terminal"
        ),
    )
    parser.add_argument(
        "--task",
        metavar="NAME",
        help="Retoma tarefa específica existente",
    )
    parser.add_argument(
        "--ruff-paths",
        nargs="*",
        default=None,
        help="Caminhos para o lint (default: src/ tests/)",
    )
    parser.add_argument(
        "--test-paths",
        nargs="*",
        default=None,
        help="Caminhos para o teste (default: tests/)",
    )
    parser.add_argument(
        "--ignore",
        nargs="*",
        default=None,
        help="Caminhos a ignorar no teste (--ignore do pytest)",
    )
    parser.add_argument(
        "--cov-source",
        nargs="*",
        default=None,
        help=(
            "Pacote(s) fonte para coverage (default: %(default)s; lê "
            "[tool.coverage.run] source do pyproject.toml — uma entrada por "
            "fonte quando há várias)"
        ),
    )
    parser.add_argument(
        "--gate",
        type=float,
        default=None,
        help=(
            "Gate mínimo de coverage, em %%. Default: o `verify.gate` de "
            f".kata/config.yaml, ou {DEFAULT_GATE:.0f}"
        ),
    )
    parser.add_argument(
        "--init-config",
        action="store_true",
        help=(
            "Propõe .kata/config.yaml a partir do manifesto (package.json, go.mod, "
            "Cargo.toml) para projetos que não são Python. Não sobrescreve um config existente"
        ),
    )
    parser.add_argument(
        "--profile",
        "--sizing",
        dest="profile",
        action="store_true",
        help=(
            "Mostra o perfil do projeto e, se houver diff, a recomendação de rota. "
            "Com --task, mede a janela da tarefa (base_commit..worktree). "
            "Não cria tarefa nem altera arquivos"
        ),
    )
    parser.add_argument(
        "--doctor",
        nargs="?",
        const="all",
        metavar="FRONTEND",
        choices=[*FRONTENDS_VALIDOS, "all"],
        help="Confere as skills de fase de um frontend (sem argumento, todos)",
    )
    parser.add_argument(
        "--install",
        metavar="FRONTEND",
        default=None,
        choices=[*FRONTENDS_VALIDOS, "all"],
        help=(
            "Instala as skills empacotadas, o agente e o subagente advisor "
            f"(copia, sem exigir clone do repo). FRONTEND: {', '.join(FRONTENDS_VALIDOS)} "
            "ou all. Pi, Tau e Codex precisam estar no PATH; o Antigravity é "
            "detectado também pelo config dir (o App não expõe `agy`)"
        ),
    )
    parser.add_argument(
        "--uninstall",
        metavar="FRONTEND",
        default=None,
        choices=[*FRONTENDS_VALIDOS, "all"],
        help="Remove as skills instaladas por --install (só o que o Kata criou)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Com --install: guarda personalização existente em .bak e substitui",
    )
    parser.add_argument(
        "--judge",
        action="store_true",
        help="Modo adversarial verification — re-executa verificações e caça fraudes",
    )
    parser.add_argument(
        "--trusted-base",
        metavar="REF",
        default=None,
        help=(
            "Com --judge: ref que o agente não controla (ex.: origin/main no CI). O "
            "piso da janela vira merge-base(REF, HEAD) e o teto do YAML é ignorado"
        ),
    )
    parser.add_argument(
        "--stamp",
        metavar="TASK",
        default=None,
        help=(
            "Grava o commit que encerra a tarefa em approved_commit — rode depois do "
            "commit. Sem --commit, usa o HEAD"
        ),
    )
    parser.add_argument(
        "--commit",
        metavar="SHA",
        default=None,
        help="Com --stamp: commit a carimbar (default: HEAD)",
    )
    parser.add_argument(
        "--require-verified",
        action="store_true",
        help="Com --judge: só sai 0 com o veredito VERIFIED",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="Gera relatório outcome-first de tarefa concluída",
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help=(
            "Gradua as fases da tarefa: followed / skipped / faked / degraded (com risco concreto)"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help=(
            "Com --judge, --audit, --doctor, --verify-task ou --check-only: imprime um objeto "
            "JSON no stdout (o texto humano vai para o stderr)"
        ),
    )
    return parser


def main() -> None:
    """Entry point do CLI kata."""
    _saida_tolerante()
    parser = _build_parser()
    args = parser.parse_args()
    _valida_combinacoes(parser, args)
    if not args.json:
        _executa(args)
        return
    _executa_com_json(args)


def _executa_com_json(args: argparse.Namespace) -> None:
    """R13-6: um objeto JSON no stdout; o texto humano de sempre vai ao stderr.

    O agente lia veredito e achados interpretando texto pt-BR com emojis e
    caixas. Aqui o stdout carrega só o objeto, e `exit_code` repete o código
    de saída para quem só tem o stdout em mãos.
    """
    global _saida_json
    _saida_json = {"mode": next(m for m in _MODOS_COM_JSON if getattr(args, m))}
    stdout = sys.stdout
    sys.stdout = sys.stderr
    code = 0
    try:
        _executa(args)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    finally:
        sys.stdout = stdout
        saida, _saida_json = _saida_json, None
    saida["exit_code"] = code
    # ASCII com escapes: um pipe cp1252 (R13-2) trocaria acentos por `?`; o
    # escape `\uXXXX` atravessa qualquer codificação sem perda.
    print(json.dumps(saida, default=str))
    sys.exit(code)


def _executa(args: argparse.Namespace) -> None:
    """Executa o modo pedido. Sai por `sys.exit` com o código do modo."""
    # --install/--uninstall não tocam em tarefa nem precisam de .kata/: são
    # sobre a instalação das skills, e têm de funcionar de qualquer diretório.
    if args.install or args.uninstall:
        _print_header(
            "INSTALL — Skills empacotadas" if args.install else "UNINSTALL — Skills empacotadas"
        )
        if args.install:
            reports, code = run_install(args.install, force=args.force)
        else:
            reports, code = run_uninstall(args.uninstall)
        for rep in reports:
            print(f"  {rep.frontend}: destino {config_dir_de(rep.frontend)}")
            for nome in rep.instaladas:
                print(f"    ✅ {nome}")
            for nome in rep.removidas:
                print(f"    🗑  {nome}")
            for nome in rep.backups:
                print(f"    💾 backup em {nome}")
            for msg in rep.recusadas:
                print(f"    ❌ {msg}")
            for msg in rep.preservadas:
                print(f"    ⚠  {msg}")
            for msg in rep.erros:
                print(f"    ⚠  {msg}")
        print()
        sys.exit(code)

    # --doctor não toca em tarefa nem precisa de .kata/: é sobre a
    # instalação das skills, e tem de funcionar de qualquer diretório.
    if args.doctor:
        _print_header("DOCTOR — Instalação das skills de fase")
        estados = doctor(None if args.doctor == "all" else args.doctor)
        _registra_json(frontends=[asdict(estado) for estado in estados])
        sys.exit(_print_doctor(estados))

    if args.profile:
        _print_header("PROFILE — Perfil do projeto e rota sugerida")
        sys.exit(_profile(args.task))

    # --init-config cria o config; vem antes de load_verify_config(), porque um
    # config quebrado não pode impedir justamente o comando que o substituiria.
    if args.init_config:
        _print_header("INIT-CONFIG — Comandos de verificação do projeto")
        sys.exit(_init_config())

    # Estes modos usam evidência já gravada, não a configuração de verificação.
    if args.report or args.audit:
        task = args.task or _pick_task()
        path = _resolve_task_or_suggest(task)
        if path is None:
            _registra_json(task=task, error="tarefa não encontrada")
            sys.exit(1)
        data = _load_task_or_exit(path, view="report" if args.report else "audit")
        if args.report:
            _step_report(task, data)
            # Tarefa em andamento não é falha; rejeição ou contradição, sim.
            sys.exit(1 if data.get("status") == "rejected" or consistency_failures(data) else 0)
        _print_header(f"AUDIT — Graduação das fases de '{task}'")
        achados = _audit_task(data)
        _registra_json(task=task, phases=achados)
        _print_audit(achados, _secao(data, "fit").get("phase_set"))
        sys.exit(1 if any(a["status"] != "followed" for a in achados) else 0)

    if args.artifact_task:
        task = args.artifact_task
        path = _task_path(task)
        if not path.exists():
            print(f"⚠  tarefa '{task}' não existe: {path}")
            print(f"   Crie com `kata --init {task}` antes de calcular as linhas devidas.")
            sys.exit(1)
        data = _load_task_or_exit(path, view="artifact")
        data = _step_artifact(task, data, prompt=False)
        _save_task(path, data)
        checks = _secao(data, "artifact")
        faltando = any(
            checks[f"{linha}_owed"] and not checks[f"{linha}_present"]
            for linha in ("intent", "auth", "pending", "twins")
        )
        print(f"\n📝  Resultado salvo em {path}")
        sys.exit(1 if faltando else 0)

    # R13-9: nada de criar `.kata/` aqui. `--check-only` no CI deixava o
    # diretório no projeto sem gravar nada nele; quem grava é `_save_task`,
    # que já cria o diretório pai.

    # --stamp não verifica nada: só fecha a janela do juiz com o commit que
    # já existe. Fica antes da leitura do config, que não tem o que dizer aqui.
    if args.stamp:
        _print_header("STAMP — Fecha a janela de diff da tarefa")
        sys.exit(_stamp_approved_commit(args.stamp, args.commit))

    # Comandos de verificação declarados pelo projeto alvo. Config quebrada
    # aborta em vez de cair no default: quem escreveu .kata/config.yaml quis
    # verificar de um jeito específico, e verificar de outro calado seria
    # reportar sucesso de algo que o projeto nunca pediu.
    try:
        config = load_verify_config()
    except ConfigError as exc:
        print(f"⚠  {exc}")
        _registra_json(error=str(exc))
        sys.exit(1)

    # Precedência do gate: flag explícita > config do projeto > 70%.
    gate = args.gate if args.gate is not None else config.gate
    if gate is None:
        gate = DEFAULT_GATE

    # R12-02: --cov-source aceita várias fontes (uma flag por source). Sem a
    # flag, o default sai do pyproject.toml — string com 1 source, lista com
    # várias — e cai na mesma resolução do gate (nargs="*" com default None
    # não pode rodar _detect_cov_source() no próprio argumento, que é avaliado
    # no parse, quando o pyproject ainda é do CWD de quem invoca).
    cov_source = args.cov_source
    if cov_source is None:
        cov_source = _detect_cov_source() if config.profile == "python" else "src"

    if config.customizado:
        print(f"▶ verificações de {config_path()} (declaradas pelo projeto)")
        # A10: com o papel declarado, o comando do projeto é executado verbatim
        # e a flag de caminho correspondente deixa de valer. Antes isso era
        # silencioso: quem passava `--test-paths tests/unit` achava que tinha
        # estreitado o escopo, e o kata rodava a suíte inteira.
        ignoradas: list[str] = []
        if args.ruff_paths and config.lint:
            ignoradas.append("--ruff-paths (verify.lint declarado)")
        # R13-3: com `coverage_runs_tests`, o comando de coverage é o teste —
        # `verify.test` fica vazio, mas as flags de teste continuam sem efeito.
        papel_teste = (
            "verify.test declarado"
            if config.test
            else "verify.coverage_runs_tests"
            if config.coverage_runs_tests
            else ""
        )
        if args.test_paths and papel_teste:
            ignoradas.append(f"--test-paths ({papel_teste})")
        if args.ignore and papel_teste:
            ignoradas.append(f"--ignore ({papel_teste})")
        if args.cov_source and config.coverage:
            ignoradas.append("--cov-source (verify.coverage declarado)")
        if ignoradas:
            print(f"  ⚠ ignorada(s): {', '.join(ignoradas)} — o comando declarado roda inteiro")

    # Modo --init
    if args.init:
        created = _init_task(args.init)
        path = _task_path(args.init)
        if not created or not path.exists():
            return
        data = _load_task_or_exit(path)
        data = _capture_base_commit(data, task=args.init)
        _avisa_domain_desconhecido(data)
        _save_task(path, data)
        # R13-5: sem terminal, ninguém responde FIT nem THINK. Seguir para as
        # fases gravava as duas como `skipped`, e o `--audit` acusava dois
        # pulos que ninguém deu — justamente no caminho de um agente, que é
        # quem roda sem terminal e vai preencher as fases no YAML a seguir.
        if not sys.stdin.isatty():
            print(
                f"\n📝  Template criado em {path}. Sem terminal, FIT e THINK ficam por "
                "responder: preencha `fit` e `think` no YAML (com `answered: true`)."
            )
            return
        data = _step_fit(args.init, data)
        _save_task(path, data)
        data = _step_think(args.init, data)
        _save_task(path, data)
        print(f"\n📝  FIT + THINK salvos em {path}")
        return

    # Modo --judge (adversarial verification)
    if args.judge:
        task = args.task or _pick_task()
        path = _resolve_task_or_suggest(task)
        if path is None:
            _registra_json(task=task, error="tarefa não encontrada")
            sys.exit(1)
        data = _load_task_or_exit(path)
        # M1 (revisão completa 2026-10): a skill já exigia `status: approved`;
        # o CLI julgava qualquer coisa e emitia veredito para tarefa em
        # andamento, o que dá a um `--judge` de CI a aparência de auditoria de
        # trabalho concluído. A guarda mora aqui porque o CLI é a interface
        # usada por script.
        status = str(data.get("status", "") or "sem status")
        if status != "approved":
            print(f"❌ JUDGE julga só tarefa concluída: '{task}' está '{status}'.")
            print("   Conclua o ciclo (VERIFY) ou use --report / --audit para o estado atual.")
            _registra_json(task=task, error=f"tarefa não aprovada (status: {status})")
            sys.exit(1)
        if args.trusted_base and _resolve_trusted_base(args.trusted_base) is None:
            # Cair de volta na janela do YAML seria julgar exatamente o que
            # a base confiável existe para não confiar.
            print(
                f"❌ base confiável '{args.trusted_base}' não resolve ou não tem merge-base "
                "com o HEAD (clone raso? use fetch-depth: 0)"
            )
            _registra_json(task=task, error=f"base confiável não resolve: {args.trusted_base}")
            sys.exit(1)
        _print_header(f"JUDGE — Verificação adversarial de '{task}'")
        result = judge_task(
            data,
            ruff_paths=args.ruff_paths,
            test_paths=args.test_paths,
            ignore=args.ignore,
            cov_source=cov_source,
            gate=gate,
            config=config,
            trusted_base=args.trusted_base,
        )
        _print_judge_verdict(result)
        _registra_json(task=task, **asdict(result))
        # A política estrita muda só o exit code, não os achados ou o veredito.
        if args.require_verified:
            if result.verdict != "VERIFIED":
                print(f"❌ --require-verified exige VERIFIED; veredito: {result.verdict}.")
                sys.exit(1)
            sys.exit(0)
        # Por compatibilidade, ressalvas e pontos cegos não reprovam por padrão.
        sys.exit(1 if result.verdict == "REFUTED" else 0)

    # Modo --check-only (CI)
    if args.check_only:
        data: dict[str, Any] = {"task": "check-only", "status": "draft"}
        data = _step_verify(
            "check-only",
            data,
            ruff_paths=args.ruff_paths,
            test_paths=args.test_paths,
            ignore=args.ignore,
            cov_source=cov_source,
            gate=gate,
            config=config,
        )
        _registra_json(status=data.get("status"), verify=data.get("verify"))
        sys.exit(0 if data.get("status") == "approved" else 1)

    # Modo --verify-task: o gate de um ciclo curto, gravado na tarefa.
    #
    # O ciclo de 9 fases roda a verificação dentro da própria sequência
    # interativa. Um ciclo menor não tem essa sequência: se chamasse
    # `--check-only`, o resultado morreria num dict local (não há _save_task
    # ali) e o `verify.*` da tarefa teria de ser transcrito pelo agente — a
    # evidência passaria a ser afirmação. Este modo existe para que o CLI
    # continue sendo quem grava o que rodou, e o agente só decida QUANDO.
    if args.verify_task:
        task = args.verify_task
        path = _task_path(task)
        if not path.exists():
            print(f"⚠  tarefa '{task}' não existe: {path}")
            print(f"   Crie com `kata --init {task}` antes de verificar.")
            _registra_json(task=task, error="tarefa não encontrada")
            sys.exit(1)
        data = _load_task_or_exit(path)
        data = _capture_base_commit(data, task=task)
        _save_task(path, data)
        data = _step_verify(
            task,
            data,
            ruff_paths=args.ruff_paths,
            test_paths=args.test_paths,
            ignore=args.ignore,
            cov_source=cov_source,
            gate=gate,
            config=config,
            criterion_met=args.criterion_met,
            path=path,
        )
        _save_task(path, data)
        print(f"\n📝  Resultado salvo em {path}")
        _registra_json(task=task, status=data.get("status"), verify=data.get("verify"))
        sys.exit(0 if data.get("status") == "approved" else 1)

    # Modo interativo: escolher ou criar tarefa
    if args.task:
        task = args.task
    else:
        task = _pick_task()

    path = _task_path(task)

    if not path.exists():
        _init_task(task)

    data = _load_task_or_exit(path) if path.exists() else {"task": task, "status": "draft"}
    data = _capture_base_commit(data, task=task)
    _avisa_domain_desconhecido(data)
    _save_task(path, data)

    data = _step_fit(task, data)
    _save_task(path, data)

    fit_route = _secao(data, "fit").get("route", "code-loop")
    fit_trivial = _secao(data, "fit").get("trivial", False)

    if not fit_trivial or args.plan or fit_route in {"question", "plan-first"}:
        data = _step_think(task, data)
        _save_task(path, data)

    if fit_route == "question":
        _save_task(path, data)
        print(f"\n📝  Resultado salvo em {path}")
        return

    if args.plan or fit_route == "plan-first":
        _save_task(path, data)
        print(f"\n📝  Plano salvo em {path}")
        print("    Próximas fases: SIMPLIFY → SURGICAL → VERIFY")
        return

    if not fit_trivial:
        data = _step_simplify(task, data)
        _save_task(path, data)
        data = _step_intent(task, data)
        _save_task(path, data)
        data = _step_surgical(task, data)
        _save_task(path, data)

    data = _step_verify(
        task,
        data,
        ruff_paths=args.ruff_paths,
        test_paths=args.test_paths,
        ignore=args.ignore,
        cov_source=cov_source,
        gate=gate,
        config=config,
        path=path,
    )
    _save_task(path, data)
    if not fit_trivial:
        data = _step_twin(task, data)
        _save_task(path, data)
    data = _step_artifact(task, data)
    _save_task(path, data)
    _step_report(task, data)

    _save_task(path, data)
    print(f"\n📝  Resultado salvo em {path}")

    if data.get("status") == "rejected" or consistency_failures(data):
        sys.exit(1)


if __name__ == "__main__":
    main()
