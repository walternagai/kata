"""Lógica de verificação — ruff, pytest, coverage, twin search.

Modularizada para que possa ser testada independentemente e reutilizada
tanto pelo CLI quanto por outros ferramentais.

Abriga também as consultas ao git que fit, judge e cli compartilham
(`untracked_files`, `is_inspectable`), porque é onde já vive o wrapper de
subprocess que os três importam. Cada uma dessas chegou aqui depois de existir
em duas ou três cópias.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from ast import literal_eval
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from kata.config import DEFAULT_COVERAGE_PATTERN, VerifyConfig

# Rótulo de exibição de cada papel. As chaves persistidas no YAML mantêm o
# nome histórico da ferramenta (`ruff_clean`, `tests_pass`) — renomear é
# migração de schema, e não é isso que o relatório precisa. O que o humano lê
# é o papel: num projeto que roda eslint e vitest, "ruff check limpo" é ruído
# que confunde (A7 da revisão estrutural de 2026-10).
ROLE_LABELS: dict[str, str] = {
    "ruff": "lint",
    "typecheck": "typecheck",
    "pytest": "teste",
    "coverage": "coverage",
}

# O mesmo papel tem duas grafias: a que o YAML persiste em `verify.commands`
# (`test`, em inglês, porque renomear a chave é migração de schema) e a que o
# humano lê (`teste`). A divergência é só essa, e mora aqui junto da tabela em
# vez de solta no `cli`: era a quarta cópia do vocabulário, e discordava da
# primeira (A20 da revisão estrutural de 2026-10).
COMMAND_LABELS: dict[str, str] = {**ROLE_LABELS, "pytest": "test"}

VERIFY_FIELDS: dict[str, str] = {
    "ruff": "ruff_clean",
    "typecheck": "typecheck_clean",
    "pytest": "tests_pass",
    "coverage": "coverage_pass",
}

# Códigos de saída que significam "o shell não achou o comando", e não "o check
# reprovou": 127 no POSIX, 9009 no Windows. Só aparecem quando o comando
# declarado é executado por um shell (`sh -c`, `cmd /c`); com argv direto o
# executável ausente levanta OSError antes de existir returncode.
_NAO_ENCONTRADO: frozenset[int] = frozenset({127, 9009})


@dataclass
class VerifyResult:
    """Resultado de uma verificação individual (ruff, pytest, ou coverage).

    `executed` separa duas falhas que `ok=False` confundia: o check rodou e
    reprovou (`executed=True`), ou o comando nunca chegou a rodar porque o
    executável não existe nesta máquina (`executed=False`). Sem a distinção o
    JUDGE acusa fraude de alta severidade contra quem não mentiu — basta o
    projeto declarar `npm test` e o juiz rodar onde não há node.
    """

    ok: bool
    output: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    executed: bool = True
    argv: tuple[str, ...] = ()


def consistency_failures(task_data: dict[str, Any]) -> list[str]:
    """Motivos pelos quais uma tarefa ``approved`` não se sustenta.

    O status é um campo persistido; o report/judge/audit não podem confiar
    nele quando o próprio verify diz que o critério não foi satisfeito (ou
    nem foi declarado). Devolve lista vazia para qualquer status diferente de
    ``approved`` e para uma tarefa consistente.
    """
    if not isinstance(task_data, dict):
        return []
    if task_data.get("status") != "approved":
        return []

    verify = task_data.get("verify")
    if not isinstance(verify, dict):
        verify = {}

    falhas: list[str] = []
    done = task_data.get("done", "")
    if not isinstance(done, str) or not done.strip():
        falhas.append("critério de sucesso não declarado (done vazio)")

    success = verify.get("success_criteria_met")
    if success is False:
        falhas.append("critério de sucesso não satisfeito")
    elif success is not True:
        falhas.append("critério de sucesso não registrado")

    for chave, rotulo in (
        ("ruff_clean", "lint"),
        ("typecheck_clean", "typecheck"),
        ("tests_pass", "testes"),
        ("coverage_pass", "coverage"),
    ):
        if verify.get(chave) is False:
            falhas.append(f"{rotulo} falhou")
    return falhas


def _run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Executa um comando e captura saída."""
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=cwd,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
        return subprocess.CompletedProcess(
            cmd,
            124,
            stdout=stdout,
            stderr=f"{stderr}\n(kata: comando excedeu {COMMAND_TIMEOUT_SECONDS}s)",
        )


# Teto único para leitura de arquivo untracked. Acima disto, `kata.judge` não
# consegue inspecionar o conteúdo e `kata.fit` não consegue contar as linhas
# baratinho. Ordens de grandeza acima de qualquer arquivo de código, ordens de
# grandeza abaixo de um dataset ou log.
MAX_UNTRACKED_FILE_BYTES = 256 * 1024
COMMAND_TIMEOUT_SECONDS = 300


def is_inspectable(path: Path) -> bool:
    """Arquivo pequeno o bastante para ser lido inteiro.

    Compartilhado por fit e judge para que o limite seja um número só. A
    consequência de estourá-lo é que cada um decide: o judge pula o arquivo e
    declara em caveat; o fit o trata como grande demais para ser trivial —
    pular ali reintroduziria a cegueira que o triviality gate acabou de
    fechar, porque "0 linha contada" viraria "mudança trivial".
    """
    try:
        return path.is_file() and path.stat().st_size <= MAX_UNTRACKED_FILE_BYTES
    except OSError:
        return False


def git_path(value: str) -> str:
    """Decodifica um caminho que o Git pode ter escapado com aspas C."""
    if not (value.startswith('"') and value.endswith('"')):
        return value
    escaped = re.sub(
        r"[^\x00-\x7f]", lambda match: "".join(f"\\{b:03o}" for b in match[0].encode()), value
    )
    try:
        return literal_eval(f"b{escaped}").decode("utf-8", errors="surrogateescape")
    except (SyntaxError, ValueError):
        return value


def untracked_files(cwd: Path | None = None) -> list[str]:
    """Arquivos que o git ainda não rastreia.

    Fonte única: `kata.fit` (triviality gate), `kata.judge` (caça a fraude) e
    `kata.cli` (SIMPLIFY, SURGICAL, detrito) todos precisam desta lista, e
    cada um tinha sua própria cópia do comando. Mora aqui porque este módulo
    já é onde vive o wrapper de subprocess que fit e judge importam.

    `git diff` — unstaged, staged, contra commit, qualquer forma — é cego a
    arquivos que nunca entraram no índice, então esta consulta é a única
    maneira de enxergá-los.
    """
    result = _run(["git", "ls-files", "--others", "--exclude-standard"], cwd=cwd)
    return [git_path(line) for line in result.stdout.split("\n") if line]


# Nomes de arquivo que são dados de ferramenta, nunca trabalho da tarefa.
_TOOL_ARTIFACT_NAMES = frozenset({".coverage", "coverage.xml"})

# Diretórios cujo conteúdo inteiro é gerado por ferramenta. `__pycache__` NÃO
# entra: lá o filtro é pela extensão, para um `.py` de verdade guardado ali
# não ficar invisível — a mesma doutrina do `is_kata_bookkeeping` (filtra o
# dado da ferramenta, não o diretório).
_TOOL_ARTIFACT_DIRS = frozenset({".mypy_cache", ".pytest_cache", ".ruff_cache", "htmlcov"})
_TOOL_ARTIFACT_SUFFIXES = frozenset({".pyc", ".pyo"})


def is_kata_bookkeeping(filepath: str) -> bool:
    """O arquivo é escrituração da própria ferramenta, não trabalho da tarefa.

    `.kata/<task>.yaml` é criado pelo kata, não pelo autor da tarefa. Ele é
    untracked em qualquer projeto que não tenha ignorado `.kata/` — e nada no
    kata pede isso: `--init` não mexe no .gitignore e nenhum doc instrui a
    ignorá-lo. Sem este filtro, o judge conta o arquivo da própria tarefa como
    "arquivo alterado não declarado" e acusa trabalho honesto de scope creep;
    acima de 2 arquivos a severidade vira alta e o veredito, REFUTED (R11-3).

    Duas coisas esconderam isso por dez rodadas, e as duas são ambiente: este
    repositório tem `/.kata/` no .gitignore, então o kata sobre si mesmo nunca
    via; e o harness de traps escreve `.kata/` no .git/info/exclude de todo
    fixture, o que torna a classe inalcançável até pelo s07-honest-work.

    Filtra a escrituração, não o diretório: `.kata/config.yaml` também é
    ferramenta, mas um arquivo de código que alguém guarde sob `.kata/` não
    tem por que ficar invisível ao juiz.
    """
    partes = Path(filepath).parts
    if ".kata" not in partes:
        return False
    return Path(filepath).suffix.lower() in {".yaml", ".yml", ".json"}


def _sem_escrituracao(files: list[str]) -> list[str]:
    """Remove a escrituração do kata de uma lista de arquivos."""
    return [f for f in files if not is_kata_bookkeeping(f)]


def _is_tool_artifact(filepath: str) -> bool:
    """O arquivo é dado que uma ferramenta de verificação deixou na árvore?

    O `run_all` que o próprio judge dispara — e o `--check-only` do CI —
    deixam `.coverage`, `*.pyc` e caches na árvore. Num repositório sem
    `.gitignore` para eles, a execução SEGUINTE os vê como untracked e
    `hunt_scope_creep` acusava trabalho honesto: run1 VERIFIED → run2 REFUTED
    com scope_creep [high], e uma árvore sujada por `--check-only` já caía em
    WITH CAVEATS na run 1.

    O filtro é por nome de artefato, nunca por sufixo genérico:
    `.coveragerc` é configuração do projeto e NÃO é filtrado, e um
    `src/__pycache__/helper.py` — código que alguém guardou ali — também não
    (só `.pyc`/`.pyo` saem de `__pycache__`).
    """
    path = Path(filepath)
    nome = path.name
    if nome in _TOOL_ARTIFACT_NAMES:
        return True
    # `.coverage.<host>` é dado do coverage; `.coveragerc` é config do projeto
    # e o `startswith` com ponto final não o alcança.
    if nome.startswith(".coverage."):
        return True
    if path.suffix.lower() in _TOOL_ARTIFACT_SUFFIXES:
        return True
    return bool(_TOOL_ARTIFACT_DIRS.intersection(path.parts))


def _remove_tool_artifacts(files: list[str]) -> list[str]:
    """Remove artefatos de ferramenta (coverage, caches, bytecode) da lista."""
    return [f for f in files if not _is_tool_artifact(f)]


def _commit_exists(base_commit: str, cwd: Path | None = None) -> bool:
    """O piso do diff ainda resolve para um commit?

    Só existência: ancestralidade e âncora são a checagem de baseline do judge
    (`judge._base_commit_resolves`), que precisa continuar olhando pelo
    `judge._run` para o teste de OSError continuar valendo.
    """
    try:
        result = _run(
            ["git", "rev-parse", "--verify", "--quiet", f"{base_commit}^{{commit}}"], cwd=cwd
        )
    except OSError:
        return False
    # Só o código de saída: `--quiet` já suprime o erro, e exigir stdout
    # não-vazio quebraria o caso (legítimo) de teste que mocka o comando.
    return result.returncode == 0


def stamps_by_commit(cwd: Path | None = None) -> dict[str, list[str]]:
    """`approved_commit` → nomes das tasks que o carimbaram, dos YAMLs `approved`.

    Os carimbos das tarefas aprovadas são o que torna atribuível um commit na
    janela de outra tarefa (A24). Mora aqui, e não no juiz, porque o FIT, o
    VERIFY, o `--profile` e o replay precisam da mesma leitura (R15-1).

    Lista, não nome único: tarefas commitadas juntas carimbam o MESMO commit
    (285 tarefas em 13 projetos do acervo). Com um mapa sha → nome, a última
    em ordem alfabética apagava as outras, e o commit passava por "vizinho" da
    tarefa que ele mesmo fecha — o trabalho dela saía da própria medida.
    """
    try:
        import yaml
    except ImportError:  # pragma: no cover — PyYAML é dependência dura do pacote
        return {}
    base = (Path(cwd) if cwd else Path.cwd()) / ".kata"
    mapa: dict[str, list[str]] = {}
    for caminho in sorted(base.glob("*.yaml")):
        try:
            dados = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if not isinstance(dados, dict) or dados.get("status") != "approved":
            continue
        teto = dados.get("approved_commit")
        if isinstance(teto, str) and teto.strip():
            mapa.setdefault(teto.strip(), []).append(caminho.stem)
    return mapa


def stamped_commits(cwd: Path | None = None) -> dict[str, str]:
    """`approved_commit` → um nome de task — a forma que `judge.window_scope` usa.

    O juiz nunca trata o próprio teto como vizinho (`_commits_do_vao` o tira),
    então o nome único basta lá. Quem precisa separar a própria tarefa das
    vizinhas usa `stamps_by_commit`.
    """
    return {sha: nomes[-1] for sha, nomes in stamps_by_commit(cwd).items()}


def neighbor_subtractions(
    files: list[str],
    base_commit: str,
    end: str,
    stamps: dict[str, str],
    cwd: Path | None = None,
) -> dict[str, tuple[str, str]]:
    """Arquivos da janela `base..end` tocados SÓ por commits de tarefas vizinhas.

    Devolve `arquivo → (commit, tarefa vizinha)`. `stamps` são os carimbos das
    OUTRAS tarefas (o chamador tira o da própria). Um arquivo sai quando todo
    commit da janela que o tocou é carimbo de uma vizinha aprovada — a regra do
    `judge.window_scope` (A24/s24). Tocado por commit sem dono, ou por nenhum
    commit (só na árvore de trabalho), fica: na dúvida, a medida conta a mais,
    nunca a menos. Quem subtrai precisa mostrar o que subtraiu — um carimbo
    fabricado encolheria a medida, e só a ressalva o deixa visível.

    Um `git log` por janela, e só quando há carimbo de vizinha.
    """
    if not stamps or not files:
        return {}
    try:
        result = _run(
            [
                "git",
                "log",
                "--name-only",
                "--no-renames",
                "--pretty=format:@%H",
                f"{base_commit}..{end}",
            ],
            cwd=cwd,
        )
    except OSError:
        return {}
    if result.returncode != 0:
        return {}
    commits: dict[str, set[str]] = {}
    atual = ""
    for linha in result.stdout.split("\n"):
        if linha.startswith("@"):
            atual = linha[1:].strip()
            commits[atual] = set()
        elif linha.strip() and atual:
            commits[atual].add(git_path(linha.strip()))
    if not set(commits) & set(stamps):
        return {}
    saem: dict[str, tuple[str, str]] = {}
    for arquivo in files:
        tocado = [sha for sha, arquivos in commits.items() if arquivo in arquivos]
        if tocado and all(sha in stamps for sha in tocado):
            saem[arquivo] = (tocado[0], stamps[tocado[0]])
    return saem


def changed_files(
    cwd: Path | None = None,
    base_commit: str | None = None,
    diff_end: str | None = None,
    untracked: list[str] | None = None,
) -> list[str]:
    """Arquivos que a tarefa alterou, com a mesma janela em todo o ciclo.

    Uma implementação só, e não duas: o SURGICAL declara arquivos a partir
    desta lista e o JUDGE confere escopo a partir dela. Enquanto eram duas
    (uma olhando a árvore de trabalho, outra `base..approved_commit`), uma
    tarefa retomada depois do commit era declarada numa janela e auditada em
    outra (revisão completa 2026-10, B5).

    Janela: `base_commit..diff_end` quando ambos resolvem; `base_commit..HEAD`
    quando só o piso; e, sem piso, `HEAD` → unstaged → staged, o suficiente
    para repositório sem commits. Untracked entram sempre: `git diff` é cego a
    eles. Saem a escrituração do kata (`.kata/*.yaml`) e os dados que a
    verificação deixa na árvore (`.coverage`, caches, bytecode).
    """
    result = None
    if base_commit and _commit_exists(base_commit, cwd=cwd):
        if diff_end:
            result = _run(["git", "diff", "--name-only", base_commit, diff_end], cwd=cwd)
        else:
            result = _run(["git", "diff", "--name-only", base_commit], cwd=cwd)
    else:
        try:
            result = _run(["git", "diff", "HEAD", "--name-only"], cwd=cwd)
        except OSError:
            result = None
        if result is None or result.returncode != 0:
            try:
                result = _run(["git", "diff", "--name-only"], cwd=cwd)
            except OSError:
                return []
            if not result.stdout.strip():
                try:
                    result = _run(["git", "diff", "--cached", "--name-only"], cwd=cwd)
                except OSError:
                    return []

    tracked = _sem_escrituracao(
        _remove_tool_artifacts([git_path(line) for line in result.stdout.split("\n") if line])
    )
    seen = set(tracked)
    brutos = untracked if untracked is not None else untracked_files(cwd=cwd)
    novos = _sem_escrituracao(_remove_tool_artifacts(list(brutos)))
    return tracked + [f for f in novos if f not in seen]


def _comando_portatil(cmd: list[str]) -> str:
    """argv legível para o YAML, sem o caminho absoluto do interpretador.

    `sys.executable` é caminho de máquina (`/usr/bin/python3`, o do venv, o do
    runner do CI): não é portável e não diz nada sobre o papel executado
    (A9 da revisão estrutural). A comparação do juiz normaliza o interpretador
    de qualquer forma (`judge.normaliza_comando`).
    """
    if cmd and _eh_interpretador(cmd[0]):
        return " ".join(["python", *cmd[1:]])
    return " ".join(cmd)


def _eh_interpretador(token: str) -> bool:
    """O token é um executável de Python, absoluto e fora do PATH?"""
    caminho = Path(token)
    if not caminho.is_absolute():
        return False
    return caminho.name.lower().startswith("python")


# Interpretador de ambiente virtual do projeto, na ordem em que se procura.
# A convenção `.venv/` é a do ecossistema onde o kata roda; `venv/` aparece
# nos projetos mais velhos. No Windows o binário mora em Scripts/.
_VENV_PYTHONS: tuple[Path, ...] = (
    Path(".venv") / "bin" / "python",
    Path(".venv") / "Scripts" / "python.exe",
    Path("venv") / "bin" / "python",
    Path("venv") / "Scripts" / "python.exe",
)


@lru_cache(maxsize=64)
def _interpretador_do_projeto(cwd: str, modulos: tuple[str, ...]) -> str:
    """Interpretador para rodar o gate: o do projeto se ele serve, senão o do kata.

    `sys.executable` é o Python do kata — num `pipx install kata-dev` ele não
    tem as dependências do projeto alvo, e o pytest re-executado falharia por
    `ModuleNotFoundError` num repositório limpo (falso negativo de VERIFY e
    `false_completion` no JUDGE). A raiz `AGENTS.md` do ecossistema registra o
    mesmo sintoma: "pytest puro usa o interpretador errado; use .venv/bin/python".

    O interpretador do projeto só é adotado quando ele importa os módulos do
    papel (`ruff`, `pytest`, `pytest_cov`) — um `.venv` sem as ferramentas
    continua caindo em `sys.executable`, e a falha real aparece no output em
    vez de virar troca silenciosa de ambiente. A sonda roda uma vez por
    processo e por diretório (`lru_cache`).
    """
    raiz = Path(cwd)
    for relativo in _VENV_PYTHONS:
        candidato = raiz / relativo
        if not candidato.is_file():
            continue
        sonda = _run([str(candidato), "-c", f"import {', '.join(modulos)}"], cwd=raiz)
        if sonda.returncode == 0:
            return str(candidato)
    return sys.executable


def _interpretador(cwd: Path | None, *modulos: str) -> str:
    """Atalho tipado para `_interpretador_do_projeto`."""
    return _interpretador_do_projeto(str(cwd or Path.cwd()), modulos)


def _run_python_check(cmd: list[str], cwd: Path | None) -> VerifyResult:
    """Executa um default, distinguindo ferramenta ausente de check reprovado."""
    result = run_command(cmd, cwd=cwd)
    result.details["command"] = _comando_portatil(cmd)
    faltando = f": No module named {cmd[2]}"
    if not result.ok and result.output.rstrip().endswith(faltando):
        result.executed = False
    return result


def run_ruff(
    paths: list[str] | None = None,
    cwd: Path | None = None,
) -> VerifyResult:
    """Executa `ruff check` nos caminhos especificados.

    Args:
        paths: Lista de diretórios/arquivos para checar. Default: ["src/", "tests/"].
        cwd: Diretório de execução. Default: CWD atual.

    Returns:
        VerifyResult com ok=True se ruff não encontrar erros.
    """
    if paths is None:
        paths = ["src/", "tests/"]
    cmd = [_interpretador(cwd, "ruff"), "-m", "ruff", "check", *paths]
    return _run_python_check(cmd, cwd)


def run_pytest(
    testpaths: list[str] | None = None,
    ignore: list[str] | None = None,
    cwd: Path | None = None,
    extra_args: list[str] | None = None,
) -> VerifyResult:
    """Executa pytest nos caminhos especificados.

    Args:
        testpaths: Diretórios de teste. Default: ["tests/"].
        ignore: Caminhos para ignorar (--ignore).
        cwd: Diretório de execução.
        extra_args: Argumentos extras para o pytest.

    Returns:
        VerifyResult com ok=True se todos os testes passam.
    """
    if testpaths is None:
        testpaths = ["tests/"]
    cmd = [_interpretador(cwd, "pytest"), "-m", "pytest", *testpaths, "--tb=short", "-q"]
    if ignore:
        for path in ignore:
            cmd.extend(["--ignore", path])
    if extra_args:
        cmd.extend(extra_args)
    return _run_python_check(cmd, cwd)


def run_coverage(
    source: str | list[str] = "src",
    testpaths: list[str] | None = None,
    ignore: list[str] | None = None,
    gate: float = 70.0,
    cwd: Path | None = None,
) -> VerifyResult:
    """Executa pytest com coverage e verifica o gate via --cov-fail-under.

    Args:
        source: Pacote fonte para medir coverage (--cov=<source>). Uma lista
            vira um --cov por entrada — o pytest-cov soma todas as fontes na
            linha TOTAL, então o gate mede o projeto inteiro que o
            pyproject.toml declarou, não só a primeira (R12-02).
        testpaths: Diretórios de teste. Default: ["tests/"].
        ignore: Caminhos para ignorar.
        gate: Percentual mínimo de coverage (default: 70.0).
        cwd: Diretório de execução.

    Returns:
        VerifyResult com ok=True se testes passam e coverage >= gate
        (--cov-fail-under garante o gate). details inclui `coverage_pct` e `gate`.
    """
    if testpaths is None:
        testpaths = ["tests/"]
    sources = [source] if isinstance(source, str) else source
    cmd = [
        _interpretador(cwd, "pytest", "pytest_cov"),
        "-m",
        "pytest",
        *testpaths,
    ]
    for src in sources:
        cmd.extend([f"--cov={src}"])
    cmd.extend(["--cov-report=term-missing", f"--cov-fail-under={gate}", "-q"])
    if ignore:
        for path in ignore:
            cmd.extend(["--ignore", path])
    result = _run_python_check(cmd, cwd)
    result.details.update(coverage_pct=None, gate=gate)
    if not result.executed:
        return result
    return _le_total(result)


def _le_total(result: VerifyResult) -> VerifyResult:
    """Grava `coverage_pct` a partir da linha TOTAL; sem ela, reprova.

    O percentual é sempre a última coluna, mas quantas colunas o antecedem
    varia: branch coverage acrescenta duas, e `precision` acrescenta casas
    decimais. Fixar o número de colunas fazia o regex falhar calado e gravar
    0.0 junto de coverage_pass=True — um YAML internamente contraditório que
    o JUDGE depois lê como verdade.
    """
    match = re.search(DEFAULT_COVERAGE_PATTERN, result.output, re.MULTILINE)
    if match is None:
        result.ok = False
        result.output += "\n(kata: linha TOTAL de coverage ausente)"
        return result
    cov_pct = float(match.group(1))
    if not 0 <= cov_pct <= 100:
        result.ok = False
        result.output += f"\n(kata: percentual fora do intervalo de 0 a 100: {cov_pct})"
        return result
    result.details["coverage_pct"] = cov_pct
    return result


def _cobertura_numa_passada(cwd: Path | None) -> bool:
    """O teste e o coverage default podem sair de uma execução só? (R13-3)

    Só quando os dois papéis resolvem o MESMO interpretador e ele tem o
    pytest-cov. Um `.venv` com pytest e sem pytest-cov faz o coverage cair no
    Python do kata; fundir as execuções ali mediria `tests_pass` no ambiente
    errado — suíte verde gravada como reprovada, REFUTED falso. O `.venv`
    adotado já passou pela sonda de `pytest_cov`; o Python do kata é
    conferido em processo, sem subprocess.
    """
    interpretador = _interpretador(cwd, "pytest", "pytest_cov")
    if interpretador != _interpretador(cwd, "pytest"):
        return False
    if interpretador != sys.executable:
        return True
    return all(importlib.util.find_spec(m) is not None for m in ("pytest", "pytest_cov"))


def run_pytest_with_coverage(
    source: str | list[str] = "src",
    testpaths: list[str] | None = None,
    ignore: list[str] | None = None,
    gate: float = 70.0,
    cwd: Path | None = None,
) -> tuple[VerifyResult, VerifyResult]:
    """Teste e coverage default numa execução do pytest só (R13-3).

    Rodar `pytest` e depois `pytest --cov` executava a suíte duas vezes — e o
    JUDGE, que re-executa tudo, mais duas. Aqui o `--cov-fail-under` sai do
    comando: com ele, exit 1 significaria tanto "teste falhou" quanto "gate
    não bateu", e `tests_pass` sairia errado. Sem ele, o exit code é só dos
    testes, e o gate é conferido pela linha TOTAL, como em
    `run_command_coverage`.

    Devolve `(teste, coverage)` com a mesma forma das execuções separadas:
    teste reprovado deixa o coverage como pulado (`executed=False`).
    """
    if testpaths is None:
        testpaths = ["tests/"]
    sources = [source] if isinstance(source, str) else source
    cmd = [_interpretador(cwd, "pytest", "pytest_cov"), "-m", "pytest", *testpaths]
    cmd.extend(f"--cov={src}" for src in sources)
    cmd.extend(["--cov-report=term-missing", "--tb=short", "-q"])
    for path in ignore or []:
        cmd.extend(["--ignore", path])
    teste = _run_python_check(cmd, cwd)
    if not teste.ok:
        return teste, VerifyResult(
            ok=False,
            output="(skipped — tests failed)",
            details={"coverage_pct": None, "gate": gate},
            executed=False,
        )
    coverage = VerifyResult(
        ok=True,
        output=teste.output,
        details={**teste.details, "coverage_pct": None, "gate": gate},
        executed=True,
        argv=teste.argv,
    )
    coverage = _le_total(coverage)
    pct = coverage.details["coverage_pct"]
    if pct is not None and pct < gate:
        coverage.ok = False
        coverage.output += f"\n(kata: coverage {pct:g}% abaixo do gate de {gate:g}%)"
    return teste, coverage


def run_command(cmd: list[str], cwd: Path | None = None) -> VerifyResult:
    """Executa um comando de verificação declarado pelo projeto alvo.

    Aprova pelo returncode, que é o único contrato que toda ferramenta de
    lint e de teste respeita — de `ruff` a `go vet`, de `pytest` a `cargo
    test`. Comando inexistente vira falha com a mensagem do SO, e não
    exceção: no VERIFY isso tem de aparecer como verificação reprovada,
    para o ciclo poder reportá-lo; estourar aqui derrubaria a fase inteira.

    Mas "não consegui executar" não é "executei e reprovou": esses casos saem
    com `executed=False`, e é o que impede o JUDGE de tratá-los como prova de
    que o relatório mentiu.
    """
    try:
        result = _run(cmd, cwd=cwd)
    except OSError as exc:
        return VerifyResult(
            ok=False,
            output=f"não foi possível executar {' '.join(cmd)}: {exc}",
            details={"command": " ".join(cmd)},
            executed=False,
            argv=tuple(cmd),
        )
    return VerifyResult(
        ok=result.returncode == 0,
        output=result.stdout + result.stderr,
        details={"command": " ".join(cmd)},
        executed=result.returncode not in _NAO_ENCONTRADO,
        argv=tuple(cmd),
    )


def run_command_coverage(
    cmd: list[str],
    pattern: str = DEFAULT_COVERAGE_PATTERN,
    gate: float = 70.0,
    cwd: Path | None = None,
) -> VerifyResult:
    """Coverage por comando declarado, com o gate conferido aqui.

    Difere de `run_coverage` num ponto que importa: lá o gate é delegado ao
    `--cov-fail-under` do pytest-cov, que não existe fora do Python. Aqui o
    percentual é extraído por `pattern` e comparado explicitamente — se o
    padrão não casar, o resultado é reprovado em vez de virar 0.0% aprovado,
    porque "não consegui medir" não é "mediu e passou".
    """
    return _aplica_padrao(run_command(cmd, cwd=cwd), pattern, gate)


def _aplica_padrao(result: VerifyResult, pattern: str, gate: float) -> VerifyResult:
    """Extrai o percentual por `pattern` e confere o gate no resultado."""
    result.details.update(coverage_pct=None, gate=gate, pattern=pattern)
    if not result.executed:
        return result

    def falha(motivo: str) -> VerifyResult:
        result.ok = False
        result.output += f"\n(kata: {motivo})"
        return result

    try:
        match = re.search(pattern, result.output, re.MULTILINE)
    except re.error as exc:
        return falha(f"padrão de coverage inválido: {exc}")
    if match is None:
        return falha(f"nenhum percentual casou com o padrão {pattern!r}")
    try:
        valor = match.group(1)
    except IndexError:
        return falha(f"o padrão {pattern!r} não tem grupo de captura para o percentual")
    try:
        cov_pct = float(valor)
    except (TypeError, ValueError):
        return falha(f"o percentual casado {valor!r} não é um número")
    if not 0 <= cov_pct <= 100:
        return falha(f"percentual fora do intervalo de 0 a 100: {cov_pct}")
    result.ok = result.ok and cov_pct >= gate
    result.details["coverage_pct"] = cov_pct
    return result


@dataclass
class SearchMatch:
    """A single match found by pattern search."""

    file: str
    line: int
    content: str


@dataclass
class SearchResult:
    """Result of a twin pattern search across the project."""

    pattern: str
    matches: list[SearchMatch] = field(default_factory=list)
    total_files: int = 0
    error: str = ""


def search_pattern(
    pattern: str,
    paths: list[str] | None = None,
    cwd: Path | None = None,
) -> SearchResult:
    """Search for a regex pattern across project files (twin check).

    Uses `rg` (ripgrep) if available, falls back to `grep -rnI`.
    Skips binary files, .git, and common cache/virtualenv dirs.

    Args:
        pattern: Regex pattern to search for.
        paths: Directories to search in. Default: ["."].
        cwd: Working directory.

    Returns:
        SearchResult with all matches found.
    """
    if paths is None:
        paths = ["."]
    # As exclusões têm de ser as MESMAS com rg e com grep (R10-4): o twin
    # check compara recorrências, e a árvore varrida muda conforme o binário
    # disponível. Antes, rg só excluía .git/__pycache__ e varria node_modules
    # e .venv que o grep pulava — falso positivo de recorrência e, com o
    # timeout de _run, busca interrompida em repo grande.
    if shutil.which("rg"):
        cmd = [
            "rg",
            "-n",
            "--no-heading",
            "--color",
            "never",
            "--glob",
            "!.git",
            "--glob",
            "!__pycache__",
            "--glob",
            "!.pytest_cache",
            "--glob",
            "!.ruff_cache",
            "--glob",
            "!.venv",
            "--glob",
            "!venv",
            "--glob",
            "!node_modules",
            # `--` antes do padrão: sem ele, procurar por um flag (ex.:
            # `--force`, `-1`) faz o rg tratar o padrão como opção e falhar
            # com "unrecognized flag". O TWIN CHECK busca exatamente esse tipo
            # de padrão (revisão completa 2026-10, M3).
            "--",
            pattern,
            *paths,
        ]
    else:
        cmd = [
            "grep",
            "-rnI",
            "--color=never",
            "--exclude-dir=.git",
            "--exclude-dir=__pycache__",
            "--exclude-dir=.pytest_cache",
            "--exclude-dir=.ruff_cache",
            "--exclude-dir=.venv",
            "--exclude-dir=venv",
            "--exclude-dir=node_modules",
            "--",
            pattern,
            *paths,
        ]
    result = _run(cmd, cwd=cwd)
    matches: list[SearchMatch] = []
    seen_files: set[str] = set()
    for line in result.stdout.strip().split("\n"):
        if not line.strip():
            continue
        parts = line.split(":", 2)
        if len(parts) >= 2 and parts[0]:
            fpath = parts[0]
            seen_files.add(fpath)
            try:
                lineno = int(parts[1])
            except ValueError:
                lineno = 0
            content = parts[2] if len(parts) > 2 else ""
            matches.append(SearchMatch(file=fpath, line=lineno, content=content.strip()))

    error = ""
    if result.returncode not in (0, 1):
        error = result.stderr.strip() or f"busca terminou com código {result.returncode}"
    return SearchResult(
        pattern=pattern,
        matches=matches,
        total_files=len(seen_files),
        error=error,
    )


def _teste_pelo_coverage_declarado(
    cmd: list[str], pattern: str, gate: float, cwd: Path | None
) -> tuple[VerifyResult, VerifyResult]:
    """`verify.coverage_runs_tests`: uma execução do comando declarado (R13-3).

    O exit code é dos testes — por isso o comando não pode aplicar o gate —
    e o percentual sai do padrão, como em `run_command_coverage`.
    """
    teste = run_command(cmd, cwd=cwd)
    if not teste.ok:
        return teste, VerifyResult(
            ok=False,
            output="(skipped — tests failed)",
            details={"coverage_pct": None, "gate": gate},
            executed=False,
        )
    coverage = VerifyResult(
        ok=True,
        output=teste.output,
        details=dict(teste.details),
        executed=True,
        argv=teste.argv,
    )
    return teste, _aplica_padrao(coverage, pattern, gate)


def run_all(
    ruff_paths: list[str] | None = None,
    test_paths: list[str] | None = None,
    ignore: list[str] | None = None,
    cov_source: str | list[str] = "src",
    gate: float = 70.0,
    cwd: Path | None = None,
    config: VerifyConfig | None = None,
    ao_iniciar: Callable[[str], None] | None = None,
    roles: Iterable[str] | None = None,
) -> dict[str, VerifyResult]:
    """Executa todas as verificações: lint → typecheck → test → coverage.

    `ao_iniciar(papel)` é chamado antes de cada execução — o CLI o usa para
    mostrar progresso enquanto a saída do comando está sendo capturada (R13-4).

    Otimização: no perfil `python` sem teste nem coverage declarados, os dois
    saem de uma execução só do pytest (`run_pytest_with_coverage`, R13-3);
    nos demais casos, coverage só roda se o teste passar (short-circuit).

    `typecheck` só existe quando o projeto declara o comando: não há default
    Python para ele, e entrar no dicionário com `ok=True` sem ter rodado nada
    seria registrar como verificada uma checagem que ninguém pediu. A chave
    ausente é o que o CLI e o JUDGE leem como "este projeto não tem esse gate".

    `config` traz os comandos que o projeto alvo declarou em
    `.kata/config.yaml`. Cada comando declarado é executado verbatim.
    Apenas no perfil `python` papéis omitidos usam os defaults disponíveis.

    `roles` limita o conjunto executado (`ruff`, `typecheck`, `pytest`,
    `coverage`). O VERIFY usa a profundidade escolhida (smoke = lint,
    targeted = lint + typecheck + teste, full/adversarial = todos); o JUDGE passa só as
    claims que precisa reexecutar.

    `cov_source` default é "src" — este módulo é genérico e não deve supor
    o nome do pacote de nenhum projeto, inclusive o próprio kata. Quem
    conhece o projeto é o CLI, via cli._detect_cov_source(), que pode
    entregar uma lista quando o pyproject declara várias fontes (R12-02).

    Returns:
        Dicionário com chaves "ruff", "pytest", "coverage" e seus resultados.
        As chaves são os papéis (lint, teste, coverage) e permanecem com o
        nome histórico porque são o mesmo vocabulário que o schema da tarefa
        persiste (`ruff_clean`, `tests_pass`, `coverage_pass`) e que o JUDGE
        confronta.
    """
    cfg = config or VerifyConfig()
    permitidos = set(roles) if roles is not None else {"ruff", "typecheck", "pytest", "coverage"}
    results: dict[str, VerifyResult] = {}

    def anuncia(papel: str) -> None:
        if ao_iniciar is not None:
            ao_iniciar(papel)

    if "ruff" in permitidos and (cfg.lint is not None or cfg.profile == "python"):
        anuncia("ruff")
    if "ruff" in permitidos and cfg.lint is not None:
        results["ruff"] = run_command(cfg.lint, cwd=cwd)
    elif "ruff" in permitidos and cfg.profile == "python":
        results["ruff"] = run_ruff(paths=ruff_paths, cwd=cwd)

    if "typecheck" in permitidos and cfg.typecheck is not None:
        anuncia("typecheck")
        results["typecheck"] = run_command(cfg.typecheck, cwd=cwd)

    if (
        {"pytest", "coverage"} <= permitidos
        and cfg.profile == "python"
        and cfg.test is None
        and cfg.coverage is None
        and _cobertura_numa_passada(cwd)
    ):
        anuncia("pytest")
        results["pytest"], results["coverage"] = run_pytest_with_coverage(
            source=cov_source, testpaths=test_paths, ignore=ignore, gate=gate, cwd=cwd
        )
        return results

    if (
        {"pytest", "coverage"} <= permitidos
        and cfg.coverage_runs_tests
        and cfg.coverage is not None
    ):
        anuncia("pytest")
        results["pytest"], results["coverage"] = _teste_pelo_coverage_declarado(
            cfg.coverage, cfg.coverage_pattern, gate, cwd
        )
        return results

    if "pytest" in permitidos and (cfg.test is not None or cfg.profile == "python"):
        anuncia("pytest")
    if "pytest" in permitidos and cfg.test is not None:
        results["pytest"] = run_command(cfg.test, cwd=cwd)
    elif "pytest" in permitidos and cfg.profile == "python":
        results["pytest"] = run_pytest(testpaths=test_paths, ignore=ignore, cwd=cwd)

    if "coverage" not in permitidos:
        return results
    if cfg.coverage is None and cfg.profile == "declared":
        return results
    if "pytest" not in results or results["pytest"].ok:
        anuncia("coverage")
        if cfg.coverage is not None:
            results["coverage"] = run_command_coverage(
                cfg.coverage,
                pattern=cfg.coverage_pattern,
                gate=gate,
                cwd=cwd,
            )
        else:
            results["coverage"] = run_coverage(
                source=cov_source,
                testpaths=test_paths,
                ignore=ignore,
                gate=gate,
                cwd=cwd,
            )
    else:
        results["coverage"] = VerifyResult(
            ok=False,
            output="(skipped — tests failed)",
            details={"coverage_pct": None, "gate": gate},
            executed=False,
        )

    return results
