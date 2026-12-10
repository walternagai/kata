#!/usr/bin/env python3
"""Analisa os projetos de ``~/dev/ninja-apps`` no método do roadmap.

Reproduz a contagem usada em ``docs/roadmap-proxima-versao.md``:

- projetos de primeiro nível e perfil de código de produção;
- ``.kata/config.yaml``, gate, ``typecheck`` e capacidade de verificação;
- tarefas em ``.kata/*.yaml``: arquivos cirúrgicos, trivialidade, rotas,
  ciclos, status, tentativas e campos novos do schema.

O script não altera os projetos. Ele imprime um resumo, pode gravar o JSON
bruto e o Markdown. A comparação com o roadmap de 2026-12-10 fica no
relatório; aqui os números são medidos de novo.

Uso:
    python3 scripts/analyze_projects.py --root ~/dev/ninja-apps
    python3 scripts/analyze_projects.py --json out.json --markdown out.md
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from kata.config import ConfigError, config_path, load_verify_config
from kata.profile import project_profile

# Faixas de arquivos cirúrgicos usadas no roadmap.
FILE_BUCKETS: tuple[tuple[str, int, int | None], ...] = (
    ("0", 0, 0),
    ("1", 1, 1),
    ("2-3", 2, 3),
    ("4-10", 4, 10),
    ("11+", 11, None),
)


def _projects(root: Path) -> list[Path]:
    return [p for p in sorted(root.iterdir()) if p.is_dir() and not p.name.startswith(".")]


def _gate_label(gate: float | None) -> str:
    if gate is None:
        return "ausente"
    return str(int(gate)) if float(gate).is_integer() else str(gate)


def _files(entry: Any) -> int:
    """Conta ``surgical.files`` aceitando dicts, strings e entradas vazias."""
    if not isinstance(entry, list):
        return 0
    return len(entry)


def _status(data: dict[str, Any]) -> str:
    return str(data.get("status") or "").split("#")[0].strip()


def _int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _percentile(values: list[int], pct: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    pos = round((pct / 100) * (len(ordered) - 1))
    return ordered[max(0, min(len(ordered) - 1, pos))]


def _bucket(files: int) -> str:
    for label, low, high in FILE_BUCKETS:
        if files >= low and (high is None or files <= high):
            return label
    return "11+"


def _task_metrics(tasks: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    files_values: list[int] = []
    routes: Counter[str] = Counter()
    cycles: Counter[str] = Counter()
    recommended: Counter[str] = Counter()
    status: Counter[str] = Counter()
    change_bands: Counter[str] = Counter()
    depths: Counter[str] = Counter()
    kinds: Counter[str] = Counter()
    bars: Counter[str] = Counter()
    phase_lengths: Counter[str] = Counter()
    policy_versions: Counter[str] = Counter()
    kata_versions: Counter[str] = Counter()
    trivial_kind: Counter[str] = Counter()
    trivial_true = 0
    trivial_multi = 0
    trivial_4_10 = 0
    fit_skipped = 0
    think_skipped = 0
    hand_back = 0
    attempts_total = 0
    with_change_files = 0
    with_change_lines = 0
    with_phase_set = 0

    for _project, data in tasks:
        fit = data.get("fit") if isinstance(data.get("fit"), dict) else {}
        think = data.get("think") if isinstance(data.get("think"), dict) else {}
        verify = data.get("verify") if isinstance(data.get("verify"), dict) else {}
        surgical = data.get("surgical") if isinstance(data.get("surgical"), dict) else {}
        change = fit.get("change") if isinstance(fit.get("change"), dict) else {}

        count = _files(surgical.get("files"))
        files_values.append(count)
        routes[str(fit.get("route") or "(vazio)")] += 1
        cycles[str(fit.get("cycle") or "(vazio)")] += 1
        recommended[str(fit.get("recommended_cycle") or "(vazio)")] += 1
        status[_status(data) or "(vazio)"] += 1
        change_bands[str(change.get("band") or "(vazio)")] += 1
        depths[str(fit.get("verification_depth") or "(vazio)")] += 1
        task_profile = fit.get("task_profile") if isinstance(fit.get("task_profile"), dict) else {}
        kinds[str(task_profile.get("kind") or "(vazio)")] += 1
        bars[str(fit.get("quality_bar") or "(vazio)")] += 1
        phase_set = fit.get("phase_set")
        phase_lengths[str(len(phase_set)) if isinstance(phase_set, list) else "(vazio)"] += 1
        if isinstance(phase_set, list) and phase_set:
            with_phase_set += 1
        policy_versions[str(fit.get("route_policy_version") or "(vazio)")] += 1
        kata_versions[str(data.get("kata_version") or "(vazio)")] += 1

        if fit.get("trivial") is True:
            trivial_true += 1
            if count > 1:
                trivial_multi += 1
            if 4 <= count <= 10:
                trivial_4_10 += 1
        trivial_kind[str(fit.get("trivial_kind") or "(vazio)")] += 1
        if fit.get("skipped") is True:
            fit_skipped += 1
        if think.get("skipped") is True:
            think_skipped += 1
        if verify.get("hand_back") is True:
            hand_back += 1
        attempts_total += _int(verify.get("attempts"))
        if isinstance(change.get("files"), int):
            with_change_files += 1
        if isinstance(change.get("lines"), int):
            with_change_lines += 1

    total = len(tasks) or 1
    return {
        "total": len(tasks),
        "files": {
            label: sum(1 for v in files_values if _bucket(v) == label)
            for label, _, _ in FILE_BUCKETS
        },
        "files_stats": {
            "median": _percentile(files_values, 50),
            "p75": _percentile(files_values, 75),
            "p90": _percentile(files_values, 90),
            "p99": _percentile(files_values, 99),
            "max": max(files_values) if files_values else 0,
        },
        "trivial": {
            "true": trivial_true,
            "multi_file": trivial_multi,
            "files_4_10": trivial_4_10,
            "kind": dict(trivial_kind),
        },
        "routes": dict(routes),
        "cycles": dict(cycles),
        "recommended": dict(recommended),
        "fit_skipped": fit_skipped,
        "think_skipped": think_skipped,
        "status": dict(status),
        "hand_back": hand_back,
        "attempts_total": attempts_total,
        "attempts_avg": attempts_total / total,
        "change_band": dict(change_bands),
        "verification_depth": dict(depths),
        "task_kind": dict(kinds),
        "quality_bar": dict(bars),
        "phase_set_lengths": dict(phase_lengths),
        "with_phase_set": with_phase_set,
        "route_policy_version": dict(policy_versions),
        "kata_version": dict(kata_versions),
        "with_change_files": with_change_files,
        "with_change_lines": with_change_lines,
    }


def _project_metrics(projects: list[Path]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    bands: Counter[str] = Counter()
    verification: Counter[str] = Counter()
    stacks: Counter[str] = Counter()
    gates: Counter[str] = Counter()
    typecheck = 0
    with_config = 0
    items: list[dict[str, Any]] = []
    prod_loc = 0
    prod_files = 0
    test_files = 0

    for project in projects:
        # Sem cache: a análise quer o estado atual, inclusive mudanças não
        # commitadas; o cache é chaveado pelo commit e esconderia essas
        # mudanças.
        profile = project_profile(project, use_cache=False)
        bands[str(profile.get("profile") or "?")] += 1
        verification[str(profile.get("verification") or "none")] += 1
        for stack in profile.get("stacks") or []:
            stacks[str(stack)] += 1
        prod_loc += _int(profile.get("prod_loc"))
        prod_files += _int(profile.get("prod_files"))
        test_files += _int(profile.get("test_files"))
        gates[_gate_label(profile.get("gate"))] += 1
        if config_path(project) is not None:
            with_config += 1
        try:
            config = load_verify_config(project)
            if config.typecheck is not None:
                typecheck += 1
        except ConfigError:
            pass
        items.append(
            {
                "name": project.name,
                "profile": profile.get("profile") or "?",
                "prod_loc": _int(profile.get("prod_loc")),
                "prod_files": _int(profile.get("prod_files")),
                "test_files": _int(profile.get("test_files")),
                "stacks": list(profile.get("stacks") or []),
                "verification": profile.get("verification") or "none",
                "gate": profile.get("gate"),
                "commands_declared": bool(profile.get("commands_declared")),
            }
        )

    return {
        "total": len(projects),
        "bands": dict(bands),
        "prod_loc_total": prod_loc,
        "prod_files_total": prod_files,
        "test_files_total": test_files,
        "with_config": with_config,
        "gates": dict(gates),
        "typecheck_declared": typecheck,
        "verification": dict(verification),
        "stacks": dict(stacks),
    }, items


def _read_tasks(projects: list[Path]) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    tasks: list[tuple[str, dict[str, Any]]] = []
    unreadable = 0
    for project in projects:
        kata_dir = project / ".kata"
        if not kata_dir.is_dir():
            continue
        for path in sorted(kata_dir.glob("*.yaml")):
            if path.name == "config.yaml":
                continue
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace")) or {}
            except Exception:
                unreadable += 1
                continue
            if not isinstance(data, dict):
                unreadable += 1
                continue
            tasks.append((project.name, data))
    return tasks, unreadable


def analyze(root: Path) -> dict[str, Any]:
    projects = _projects(root)
    project_metrics, items = _project_metrics(projects)
    tasks, unreadable = _read_tasks(projects)
    task_metrics = _task_metrics(tasks)
    task_metrics["unreadable"] = unreadable
    with_tasks = len({project for project, _ in tasks})
    project_metrics["with_tasks"] = with_tasks
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "root": str(root),
        "projects": project_metrics,
        "project_items": items,
        "tasks": task_metrics,
    }


def render_markdown(data: dict[str, Any]) -> str:
    p = data["projects"]
    t = data["tasks"]
    lines = [
        "# Análise dos projetos de `~/dev/ninja-apps`",
        "",
        f"Gerado em `{data['generated_at']}` a partir de `{data['root']}`.",
        "",
        "## Projetos",
        "",
        "| Métrica | Valor |",
        "|---|---:|",
        f"| Projetos de primeiro nível | {p['total']} |",
        f"| Com `.kata/` e tarefas | {p['with_tasks']} |",
        f"| Com `.kata/config.yaml` | {p['with_config']} |",
        f"| Declaram `typecheck` | {p['typecheck_declared']} |",
        f"| Linhas de produção | {p['prod_loc_total']} |",
        f"| Arquivos de produção | {p['prod_files_total']} |",
        f"| Arquivos de teste | {p['test_files_total']} |",
        "",
        "### Faixas de projeto",
        "",
        "| Faixa | Projetos |",
        "|---|---:|",
    ]
    for band in ("S", "M", "L", "XL", "?"):
        if p["bands"].get(band):
            lines.append(f"| {band} | {p['bands'][band]} |")
    lines.extend(["", "### Verificação e gates", "", "| Item | Projetos |", "|---|---:|"])
    for label, value in sorted(p["verification"].items()):
        lines.append(f"| {label} | {value} |")
    lines.extend(["", "| Gate | Projetos |", "|---|---:|"])
    for label, value in sorted(
        p["gates"].items(), key=lambda item: (item[0] == "ausente", item[0])
    ):
        lines.append(f"| {label} | {value} |")

    lines.extend(
        [
            "",
            "## Tarefas",
            "",
            "| Métrica | Valor |",
            "|---|---:|",
            f"| Tarefas lidas | {t['total']} |",
            f"| YAML ilegível | {t['unreadable']} |",
            f"| Com `fit.phase_set` | {t['with_phase_set']} |",
            f"| Com `fit.change.files` | {t['with_change_files']} |",
            f"| Com `fit.change.lines` | {t['with_change_lines']} |",
            f"| `fit.skipped` | {t['fit_skipped']} |",
            f"| `think.skipped` | {t['think_skipped']} |",
            f"| `hand_back` | {t['hand_back']} |",
            f"| Tentativas/tarefa | {t['attempts_avg']:.2f} |",
            "",
            "### Arquivos cirúrgicos",
            "",
            "| Arquivos | Tarefas |",
            "|---|---:|",
        ]
    )
    for label, _, _ in FILE_BUCKETS:
        lines.append(f"| {label} | {t['files'][label]} |")
    stats = t["files_stats"]
    lines.extend(
        [
            "",
            f"Mediana {stats['median']}, p75 {stats['p75']}, p90 {stats['p90']}, "
            f"p99 {stats['p99']}, máximo {stats['max']}.",
            "",
            "### Trivialidade",
            "",
            "| Item | Tarefas |",
            "|---|---:|",
            f"| `fit.trivial: true` | {t['trivial']['true']} |",
            f"| Dessas, >1 arquivo | {t['trivial']['multi_file']} |",
            f"| Dessas, 4–10 arquivos | {t['trivial']['files_4_10']} |",
        ]
    )
    for kind, value in sorted(t["trivial"]["kind"].items()):
        lines.append(f"| `trivial_kind: {kind}` | {value} |")

    for title, key in (
        ("Rotas", "routes"),
        ("Ciclos registrados", "cycles"),
        ("Recomendações", "recommended"),
        ("Status", "status"),
        ("Faixas de mudança", "change_band"),
        ("Profundidade de verificação", "verification_depth"),
        ("Tipo de tarefa", "task_kind"),
        ("Barra de qualidade", "quality_bar"),
        ("`route_policy_version`", "route_policy_version"),
        ("`kata_version`", "kata_version"),
    ):
        lines.extend(["", f"### {title}", "", "| Valor | Tarefas |", "|---|---:|"])
        for label, value in sorted(t[key].items(), key=lambda item: (-item[1], item[0])):
            lines.append(f"| `{label}` | {value} |")

    lines.extend(
        [
            "",
            "## Projetos por faixa",
            "",
            "| Projeto | Faixa | LOC | Arquivos | Testes | Gate | Verificação |",
            "|---|---|---:|---:|---:|---:|---|",
        ]
    )
    for item in sorted(data["project_items"], key=lambda row: (-row["prod_loc"], row["name"])):
        gate = "—" if item["gate"] is None else _gate_label(item["gate"])
        lines.append(
            f"| `{item['name']}` | {item['profile']} | {item['prod_loc']} | "
            f"{item['prod_files']} | {item['test_files']} | {gate} | {item['verification']} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Analisa os projetos de ~/dev/ninja-apps")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.home() / "dev" / "ninja-apps",
        help="Raiz com os projetos",
    )
    parser.add_argument("--json", type=Path, default=None, help="Grava o JSON bruto")
    parser.add_argument("--markdown", type=Path, default=None, help="Grava o Markdown")
    args = parser.parse_args(argv)

    data = analyze(args.root)
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    markdown = render_markdown(data)
    if args.markdown is not None:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown, encoding="utf-8")
    p = data["projects"]
    t = data["tasks"]
    print(
        f"projetos={p['total']} com_tarefas={p['with_tasks']} "
        f"config={p['with_config']} typecheck={p['typecheck_declared']} "
        f"tarefas={t['total']} ilegiveis={t['unreadable']} "
        f"trivial={t['trivial']['true']} borda={t['trivial']['kind'].get('borda', 0)} "
        f"ciclo_vazio={t['cycles'].get('(vazio)', 0)}"
    )
    if args.markdown is None and args.json is None:
        print(markdown)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
