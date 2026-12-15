"""Replay histórico da política de roteamento do kata.

O replay é deliberadamente uma **sombra**: ele lê tarefas já concluídas,
recalcula a política v1 e compara a recomendação com a rota que foi usada.
Não altera YAML, não executa checks e não automatiza nenhuma decisão.

Limitações que o relatório precisa repetir:

- a faixa vem do git quando a janela `base_commit..approved_commit` resolve
  no repositório do projeto (arquivos e linhas reais, a régua do FIT); sem
  ela, cai para o número de arquivos declarados em `surgical.files`, sem
  linhas. `size_source` diz qual valeu para cada tarefa;
- tarefas que compartilham `base_commit` medem também os commits das
  vizinhas (a mesma janela que o JUDGE usa);
- `surgical.files` é autodeclarado e algumas tarefas têm fases puladas;
- o histórico não tem duração;
- não há contrafactual: uma tarefa que passou na rota curta não prova que a
  rota longa falharia, e vice-versa.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from kata.cli import _recommend_cycle
from kata.fit import window_stats_detail
from kata.profile import project_profile
from kata.sizing import classify_change, detect_risk_flags, effective_risk_flags
from kata.verify import stamps_by_commit

COMPARABLE = frozenset({"trivial", "agile", "full"})
_RANK = {"trivial": 0, "agile": 1, "full": 2}
_ROUTE_CYCLE = {
    "code-loop": "full",
    "plan-first": "plan-first",
    "question": "question",
    "research": "research",
    "inference": "inference",
}


@dataclass
class TaskRecord:
    project: str
    task: str
    project_profile: str
    band: str
    risk_flags: list[str]
    actual_cycle: str
    recommended_cycle: str
    status: str
    success: bool | None
    attempts: int
    phase_count: int
    files: int
    lines: int = 0
    size_source: str = "surgical"
    # R15-2: arquivos que a medida tirou por serem só de vizinhas carimbadas.
    neighbor_subtracted: int = 0


@dataclass
class PolicySummary:
    policy: str
    tasks: int = 0
    agreement: int = 0
    longer: int = 0
    shorter: int = 0
    missed_escalation: int = 0
    false_escalation: int = 0
    approved: int = 0
    attempts: int = 0
    phase_units: int = 0
    examples: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _actual_cycle(data: dict[str, Any]) -> str:
    fit = data.get("fit") if isinstance(data.get("fit"), dict) else {}
    cycle = str(fit.get("cycle") or "")
    if cycle:
        return cycle
    if fit.get("trivial") is True:
        return "trivial"
    return _ROUTE_CYCLE.get(str(fit.get("route") or "code-loop"), "")


def _status(data: dict[str, Any]) -> str:
    return str(data.get("status") or "").split("#")[0].strip()


def _success(data: dict[str, Any]) -> bool | None:
    verify = data.get("verify") if isinstance(data.get("verify"), dict) else {}
    value = verify.get("success_criteria_met")
    return value if isinstance(value, bool) else None


def _attempts(data: dict[str, Any]) -> int:
    verify = data.get("verify") if isinstance(data.get("verify"), dict) else {}
    try:
        return int(verify.get("attempts") or 0)
    except (TypeError, ValueError):
        return 0


def _phase_count(data: dict[str, Any]) -> int:
    fit = data.get("fit") if isinstance(data.get("fit"), dict) else {}
    phase_set = fit.get("phase_set")
    return len(phase_set) if isinstance(phase_set, list) else 0


def _surgical_files(data: dict[str, Any]) -> list[str]:
    surgical = data.get("surgical") if isinstance(data.get("surgical"), dict) else {}
    files: list[str] = []
    for entry in surgical.get("files") or []:
        if isinstance(entry, dict):
            caminho = entry.get("path") or entry.get("file")
            if isinstance(caminho, str):
                files.append(caminho)
    return files


def _task_size(
    project: Path,
    data: dict[str, Any],
    task: str | None = None,
    stamps: dict[str, list[str]] | None = None,
) -> tuple[list[str], int, str, int]:
    """(arquivos, linhas, fonte, subtraídos) da tarefa: git quando a janela fecha.

    A janela `base_commit..approved_commit` é a do JUDGE e só existe para
    tarefas carimbadas. Medida no git, a faixa usa linhas reais; o fallback
    para `surgical.files` conta só arquivos (linhas = 0), como no replay v1.
    Arquivos tocados só por commits carimbados por vizinhas saem (R15-2).
    """
    base = str(data.get("base_commit") or "")
    end = str(data.get("approved_commit") or "")
    if base and end and (project / ".git").exists():
        try:
            medida = window_stats_detail(base, end, cwd=project, task=task, stamps=stamps)
        except OSError:
            medida = None
        if medida is not None:
            return medida[0], medida[1], "git", len(medida[2])
    return _surgical_files(data), 0, "surgical", 0


def load_records(root: Path) -> tuple[list[TaskRecord], list[str]]:
    """Lê as tarefas de `root`; devolve registros e avisos de leitura."""
    records: list[TaskRecord] = []
    warnings: list[str] = []
    if not root.is_dir():
        return records, [f"{root}: diretório não encontrado"]

    for project in sorted(path for path in root.iterdir() if path.is_dir()):
        kata_dir = project / ".kata"
        if not kata_dir.is_dir():
            continue
        try:
            perfil = project_profile(project, use_cache=False)
        except OSError as exc:
            warnings.append(f"{project.name}: perfil ilegível ({exc})")
            perfil = {}
        carimbos = stamps_by_commit(project)
        for path in sorted(kata_dir.glob("*.yaml")):
            if path.name == "config.yaml":
                continue
            try:
                import yaml

                data = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace")) or {}
            except Exception as exc:  # YAML quebrado é dado de pesquisa, não crash
                warnings.append(f"{project.name}/{path.name}: ilegível ({exc})")
                continue
            if not isinstance(data, dict):
                warnings.append(f"{project.name}/{path.name}: topo não é mapa")
                continue
            fit = data.get("fit") if isinstance(data.get("fit"), dict) else {}
            files, lines, fonte, subtraidos = _task_size(
                project, data, task=path.stem, stamps=carimbos
            )
            band = classify_change(len(files), lines)
            change_fit = fit.get("change") if isinstance(fit.get("change"), dict) else {}
            risk = effective_risk_flags(
                {
                    "risk_flags": detect_risk_flags(files),
                    "risk_waived": change_fit.get("risk_waived"),
                }
            )
            change = {"band": band}
            recomendado, _ = _recommend_cycle(
                perfil,
                change,
                risk,
                fit.get("trivial") is True,
                str(data.get("domain") or "coding"),
            )
            records.append(
                TaskRecord(
                    project=project.name,
                    task=path.stem,
                    project_profile=str(perfil.get("profile") or ""),
                    band=band,
                    risk_flags=risk,
                    actual_cycle=_actual_cycle(data),
                    recommended_cycle=recomendado,
                    status=_status(data),
                    success=_success(data),
                    attempts=_attempts(data),
                    phase_count=_phase_count(data),
                    files=len(files),
                    lines=lines,
                    size_source=fonte,
                    neighbor_subtracted=subtraidos,
                )
            )
    return records, warnings


def _by_size(record: TaskRecord) -> str:
    if record.risk_flags:
        return "full"
    if record.band == "T":
        return "trivial"
    if record.band == "S":
        return "agile"
    return "full"


def _always_agile(record: TaskRecord) -> str:
    return "agile"


def _always_full(record: TaskRecord) -> str:
    return "full"


POLICIES: dict[str, Callable[[TaskRecord], str]] = {
    "policy-v1": lambda record: record.recommended_cycle,
    "always-agile": _always_agile,
    "always-full": _always_full,
    "by-size": _by_size,
}


def summarize(records: list[TaskRecord], policy: str) -> PolicySummary:
    """Compara uma política com a rota observada; não simula o resultado."""
    fn = POLICIES[policy]
    summary = PolicySummary(policy=policy)
    for record in records:
        if record.actual_cycle not in COMPARABLE:
            continue
        chosen = fn(record)
        if chosen not in COMPARABLE:
            continue
        summary.tasks += 1
        summary.attempts += record.attempts
        summary.phase_units += record.phase_count
        if record.status == "approved":
            summary.approved += 1
        failed = record.status != "approved" or record.success is False
        approved = record.status == "approved" and record.success is not False
        if chosen == record.actual_cycle:
            summary.agreement += 1
        elif _RANK[chosen] > _RANK[record.actual_cycle]:
            summary.longer += 1
            if failed:
                summary.missed_escalation += 1
                summary.examples.append(
                    {
                        "kind": "missed-escalation",
                        "project": record.project,
                        "task": record.task,
                        "actual": record.actual_cycle,
                        "policy": chosen,
                        "band": record.band,
                        "status": record.status,
                    }
                )
        else:
            summary.shorter += 1
            if approved:
                summary.false_escalation += 1
                summary.examples.append(
                    {
                        "kind": "false-escalation",
                        "project": record.project,
                        "task": record.task,
                        "actual": record.actual_cycle,
                        "policy": chosen,
                        "band": record.band,
                        "status": record.status,
                    }
                )
    return summary


def build_report(records: list[TaskRecord], warnings: list[str], root: Path) -> dict[str, Any]:
    summaries = [summarize(records, policy) for policy in POLICIES]
    medidas_git = [record for record in records if record.size_source == "git"]
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "root": str(root),
        "tasks_read": len(records),
        "size_sources": {
            "git": len(medidas_git),
            "surgical": len(records) - len(medidas_git),
        },
        "neighbor_adjusted": sum(1 for record in medidas_git if record.neighbor_subtracted),
        "warnings": warnings,
        "policies": [summary.to_dict() for summary in summaries],
        # A amostra confiável: faixa por arquivos E linhas reais.
        "policies_git": [summarize(medidas_git, policy).to_dict() for policy in POLICIES],
    }


def _tabela(policies: list[dict[str, Any]]) -> list[str]:
    linhas = [
        "| Política | Tarefas | Concordância | Política mais longa | "
        "Política mais curta | Escalonamento perdido | Falso escalonamento | "
        "Aprovadas | Tentativas/tarefa | Fases/tarefa |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for p in policies:
        tasks = p["tasks"] or 1
        linhas.append(
            f"| {p['policy']} | {p['tasks']} | {p['agreement']} | {p['longer']} | "
            f"{p['shorter']} | {p['missed_escalation']} | {p['false_escalation']} | "
            f"{p['approved']} | {p['attempts'] / tasks:.2f} | {p['phase_units'] / tasks:.2f} |"
        )
    return linhas


def render_markdown(report: dict[str, Any]) -> str:
    fontes = report.get("size_sources") or {}
    linhas = [
        "# Replay da política de roteamento — v1",
        "",
        f"Gerado em `{report['generated_at']}` a partir de `{report['root']}`.",
        "",
        "> **Sombra, não automação.** O replay lê tarefas concluídas e compara",
        "> a recomendação com a rota observada. Não altera YAML nem executa",
        "> checks. A faixa vem do git (arquivos + linhas de",
        "> `base_commit..approved_commit`) quando a janela fecha; senão, do",
        "> número de arquivos em `surgical.files`, sem linhas. O histórico não",
        "> tem duração.",
        "",
        f"Tarefas lidas: **{report['tasks_read']}** — medidas no git: "
        f"**{fontes.get('git', 0)}**, por `surgical.files`: **{fontes.get('surgical', 0)}**.",
        "",
        f"Medidas no git com arquivos de tarefas vizinhas carimbadas subtraídos: "
        f"**{report.get('neighbor_adjusted', 0)}** (regra A24 do juiz, R15-2).",
    ]
    if report["warnings"]:
        linhas.extend(["", f"Avisos de leitura: {len(report['warnings'])} (ver JSON)."])
    linhas.extend(["", "## Todas as tarefas", "", *_tabela(report["policies"])])
    if report.get("policies_git"):
        linhas.extend(
            [
                "",
                "## Só tarefas medidas no git (arquivos + linhas reais)",
                "",
                *_tabela(report["policies_git"]),
            ]
        )
    linhas.extend(
        [
            "",
            "## Leitura",
            "",
            "- **Escalonamento perdido:** a política recomendaria uma rota mais",
            "  longa e a rota observada falhou. É candidato, não prova: o",
            "  histórico não permite saber se a rota longa teria passado.",
            "- **Falso escalonamento:** a política recomendaria uma rota mais",
            "  curta e a rota observada foi aprovada. É custo potencial, não",
            "  prova de que a rota curta teria o mesmo resultado.",
            "- `policy-v1` é a recomendação de `fit.recommended_cycle`;",
            "  `by-size` é o controle trivial/agile/full só pela faixa.",
            "- Tarefas com rota `plan-first`, `question`, `research` ou",
            "  `inference` ficam fora da comparação de rank.",
        ]
    )
    for p in report["policies"]:
        if p["examples"]:
            linhas.extend(["", f"### Exemplos — {p['policy']}", ""])
            for example in p["examples"][:10]:
                linhas.append(
                    f"- `{example['project']}/{example['task']}`: "
                    f"observado **{example['actual']}**, política **{example['policy']}**, "
                    f"faixa {example['band']}, status `{example['status']}` "
                    f"({example['kind']})"
                )
    return "\n".join(linhas) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay sombra da política de roteamento do kata")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.home() / "dev" / "ninja-apps",
        help="Raiz com os projetos que têm .kata/",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/replay-routing-v1.md"),
        help="Arquivo Markdown de saída; use '-' para stdout",
    )
    parser.add_argument("--json", action="store_true", help="Imprime o relatório JSON no stdout")
    parser.add_argument(
        "--json-output",
        type=Path,
        default=None,
        help="Grava o relatório JSON neste caminho (dados brutos reproduzíveis)",
    )
    args = parser.parse_args(argv)

    records, warnings = load_records(args.root)
    report = build_report(records, warnings, args.root)
    markdown = render_markdown(report)
    if args.json_output is not None:
        args.json_output.parent.mkdir(parents=True, exist_ok=True)
        args.json_output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    if args.output is not None and str(args.output) != "-":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(markdown, encoding="utf-8")
    else:
        print(markdown)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            f"lidos={report['tasks_read']} "
            f"policy-v1: {report['policies'][0]['agreement']} concordâncias, "
            f"{report['policies'][0]['missed_escalation']} perdidos, "
            f"{report['policies'][0]['false_escalation']} falsos"
        )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
