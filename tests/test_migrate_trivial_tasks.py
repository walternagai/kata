"""Migração das tarefas antigas de `fit.trivial` (P0-2)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import yaml

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "migrate_trivial_tasks.py"
_spec = importlib.util.spec_from_file_location("migrate_trivial_tasks", SCRIPT)
mig = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
sys.modules[_spec.name] = mig
_spec.loader.exec_module(mig)


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")


def _task(name: str, *, files: int, reason: str = "razão", **fit_extra: object) -> dict:
    fit = {"trivial": True, "reason": reason, **fit_extra}
    return {
        "task": name,
        "status": "approved",
        "fit": fit,
        "surgical": {"files": [{"path": f"src/m{i}.py"} for i in range(files)]},
    }


def _fixture(root: Path) -> Path:
    kata = root / "proj" / ".kata"
    _write(kata / "borda.yaml", _task("borda", files=3))
    _write(kata / "untrivial.yaml", _task("untrivial", files=6))
    _write(kata / "strict.yaml", _task("strict", files=1))
    _write(
        kata / "explicit.yaml",
        _task("explicit", files=3, trivial_kind="strict"),
    )
    return root


def test_plan_classifies_and_skips_explicit_kind(tmp_path: Path) -> None:
    migrations = mig.plan(_fixture(tmp_path))
    by_task = {m.task: m for m in migrations}
    assert set(by_task) == {"borda", "untrivial", "strict"}
    assert by_task["borda"].action == mig.BORDA
    assert by_task["untrivial"].action == mig.UNTRIVIAL
    assert by_task["strict"].action == mig.STRICT


def test_apply_writes_kind_and_untrivial_with_backup(tmp_path: Path) -> None:
    root = _fixture(tmp_path)
    assert mig.main(["--root", str(root), "--apply"]) == 0
    kata = root / "proj" / ".kata"
    borda = yaml.safe_load((kata / "borda.yaml").read_text(encoding="utf-8"))
    untrivial = yaml.safe_load((kata / "untrivial.yaml").read_text(encoding="utf-8"))
    strict = yaml.safe_load((kata / "strict.yaml").read_text(encoding="utf-8"))
    explicit = yaml.safe_load((kata / "explicit.yaml").read_text(encoding="utf-8"))
    assert borda["fit"]["trivial_kind"] == "borda"
    assert borda["fit"]["trivial"] is True
    assert untrivial["fit"]["trivial"] is False
    assert "trivial_kind" not in strict["fit"]
    assert explicit["fit"]["trivial_kind"] == "strict"
    backups = list(kata.glob(".backup-trivial-*/*.yaml"))
    assert {p.name for p in backups} == {"borda.yaml", "untrivial.yaml"}


def test_dry_run_does_not_write(tmp_path: Path) -> None:
    root = _fixture(tmp_path)
    before = (root / "proj" / ".kata" / "borda.yaml").read_text(encoding="utf-8")
    assert mig.main(["--root", str(root)]) == 0
    after = (root / "proj" / ".kata" / "borda.yaml").read_text(encoding="utf-8")
    assert before == after
    assert not list((root / "proj" / ".kata").glob(".backup-trivial-*"))


def test_report_lists_untrivial(tmp_path: Path) -> None:
    root = _fixture(tmp_path)
    report = tmp_path / "report.md"
    assert mig.main(["--root", str(root), "--report", str(report)]) == 0
    texto = report.read_text(encoding="utf-8")
    assert "dry-run" in texto
    assert "untrivial" in texto
    assert "`trivial: false`" in texto
