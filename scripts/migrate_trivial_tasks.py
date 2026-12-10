#!/usr/bin/env python3
"""Migra tarefas antigas de `fit.trivial` para o schema do kata 0.19.0.

A regra vem do roadmap (P0-2): tarefas sem `fit.trivial_kind` são lidas como
`strict`. O script:

1. lista `fit.trivial: true` sem `trivial_kind` preenchido;
2. grava `trivial_kind: borda` quando `surgical.files` tem 2–5 arquivos e
   `fit.reason` não está vazio;
3. marca `trivial: false` quando há mais de 5 arquivos ou `reason` vazio —
   e lista a tarefa para revisão;
4. não toca em tarefa que já tem `trivial_kind` explícito.

Por padrão o script só mostra o plano (`--dry-run`). Para escrever, use
`--apply`; cada arquivo alterado ganha uma cópia em
`.kata/.backup-trivial-<timestamp>/` antes da escrita.

Uso:
    python3 scripts/migrate_trivial_tasks.py --root ~/dev/ninja-apps
    python3 scripts/migrate_trivial_tasks.py --root ~/dev/ninja-apps --apply
"""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

BORDA = "borda"
UNTRIVIAL = "untrivial"
STRICT = "strict"


@dataclass
class Migration:
    """Uma tarefa que a migração encontrou, com a ação planejada."""

    project: str
    task: str
    path: Path
    action: str
    files: int
    reason: str

    def describe(self) -> str:
        return (
            f"{self.project}/{self.task}: {self.action} "
            f"({self.files} arquivo(s), reason={'sim' if self.reason else 'não'})"
        )


def _files(surgical: dict[str, Any]) -> int:
    """Conta `surgical.files`, aceitando dicts (`path`) e strings."""
    entries = surgical.get("files")
    return len(entries) if isinstance(entries, list) else 0


def _reason(fit: dict[str, Any]) -> str:
    return str(fit.get("reason") or "").strip()


def _load(path: Path) -> dict[str, Any] | None:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace")) or {}
    except Exception as exc:  # YAML quebrado é dado do usuário, não crash
        print(f"aviso: {path}: ilegível ({exc})", file=sys.stderr)
        return None
    if not isinstance(data, dict):
        print(f"aviso: {path}: topo não é mapa", file=sys.stderr)
        return None
    return data


def plan(root: Path) -> list[Migration]:
    """Devolve todas as tarefas que precisam de migração, sem escrever nada."""
    migrations: list[Migration] = []
    if not root.is_dir():
        raise SystemExit(f"{root}: diretório não encontrado")

    for project in sorted(path for path in root.iterdir() if path.is_dir()):
        kata_dir = project / ".kata"
        if not kata_dir.is_dir():
            continue
        for path in sorted(kata_dir.glob("*.yaml")):
            if path.name == "config.yaml":
                continue
            data = _load(path)
            if data is None:
                continue
            fit = data.get("fit") if isinstance(data.get("fit"), dict) else {}
            if fit.get("trivial") is not True:
                continue
            kind = str(fit.get("trivial_kind") or "").strip()
            if kind:
                continue
            surgical = data.get("surgical") if isinstance(data.get("surgical"), dict) else {}
            files = _files(surgical)
            reason = _reason(fit)
            if 2 <= files <= 5 and reason:
                action = BORDA
            elif files > 5 or not reason:
                action = UNTRIVIAL
            else:
                action = STRICT
            migrations.append(
                Migration(
                    project=project.name,
                    task=path.stem,
                    path=path,
                    action=action,
                    files=files,
                    reason=reason,
                )
            )
    return migrations


def _apply_one(migration: Migration, backup_dir: Path) -> None:
    """Grava a ação no YAML, preservando os dados e guardando backup."""
    data = _load(migration.path)
    if data is None:
        raise RuntimeError(f"{migration.path}: sumiu entre o plano e a escrita")
    fit = data.get("fit")
    if not isinstance(fit, dict):  # pragma: no cover - o plano já filtrou
        raise RuntimeError(f"{migration.path}: fit não é mapa")
    backup_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(migration.path, backup_dir / migration.path.name)
    if migration.action == BORDA:
        fit["trivial_kind"] = BORDA
    elif migration.action == UNTRIVIAL:
        fit["trivial"] = False
    else:  # pragma: no cover - STRICT não é escrito
        return
    temp = migration.path.with_suffix(migration.path.suffix + ".tmp")
    temp.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    temp.replace(migration.path)


def render_report(migrations: list[Migration], applied: bool) -> str:
    total = len(migrations)
    borda = [m for m in migrations if m.action == BORDA]
    untrivial = [m for m in migrations if m.action == UNTRIVIAL]
    strict = [m for m in migrations if m.action == STRICT]
    linhas = [
        "# Migração de `fit.trivial` — kata 0.19.0",
        "",
        f"Modo: **{'apply' if applied else 'dry-run'}**.",
        "",
        f"- Tarefas encontradas: **{total}**",
        f"- `trivial_kind: borda`: **{len(borda)}**",
        f"- `trivial: false` (revisar): **{len(untrivial)}**",
        f"- `strict` (já compatível, sem escrita): **{len(strict)}**",
        "",
    ]
    if untrivial:
        linhas.extend(["## Revisar", "", "| Projeto | Tarefa | Arquivos |", "|---|---|---:|"])
        linhas.extend(
            f"| {m.project} | {m.task} | {m.files} |"
            for m in sorted(untrivial, key=lambda m: m.describe())
        )
        linhas.append("")
    return "\n".join(linhas)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.home() / "dev" / "ninja-apps",
        help="Raiz com os projetos que têm .kata/",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Escreve as mudanças (com backup); sem esta flag, só mostra o plano",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Grava o plano/resumo em Markdown neste caminho",
    )
    args = parser.parse_args(argv)

    migrations = plan(args.root)
    borda = [m for m in migrations if m.action == BORDA]
    untrivial = [m for m in migrations if m.action == UNTRIVIAL]
    strict = [m for m in migrations if m.action == STRICT]
    print(
        f"tarefas encontradas={len(migrations)} "
        f"borda={len(borda)} untrivial={len(untrivial)} strict={len(strict)} "
        f"modo={'apply' if args.apply else 'dry-run'}"
    )
    for migration in untrivial:
        print(f"revisar: {migration.describe()}")

    if args.apply:
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        by_project: dict[str, Path] = {}
        for migration in migrations:
            if migration.action == STRICT:
                continue
            backup = by_project.setdefault(
                migration.project,
                migration.path.parent / f".backup-trivial-{timestamp}",
            )
            _apply_one(migration, backup)
        print(
            f"aplicado: {len(borda) + len(untrivial)} arquivo(s), "
            f"backup em .backup-trivial-{timestamp}/"
        )

    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(render_report(migrations, args.apply), encoding="utf-8")
        print(f"relatório: {args.report}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv[1:]))
