"""Replay sombra do roteamento — leitura, comparação e relatório."""

from __future__ import annotations

from pathlib import Path

import yaml

from kata import replay


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _task(
    task: str,
    *,
    cycle: str,
    status: str,
    files: int,
    success: bool,
    attempts: int = 1,
) -> dict:
    return {
        "task": task,
        "status": status,
        "domain": "coding",
        "fit": {
            "trivial": False,
            "route": "code-loop",
            "cycle": cycle,
            "change": {"files": files, "lines": 0, "band": ""},
        },
        "surgical": {"files": [{"path": f"src/m{i}.py", "necessary": True} for i in range(files)]},
        "verify": {
            "success_criteria_met": success,
            "attempts": attempts,
        },
    }


def _fixture(tmp_path: Path) -> Path:
    project = tmp_path / "proj"
    _write(project / "pyproject.toml", "[project]\nname = 'x'\n")
    _write(project / "src" / "app.py", "a = 1\n")
    _write(project / "tests" / "test_app.py", "def test_x():\n    assert True\n")
    tasks = {
        "missed": _task("missed", cycle="agile", status="rejected", files=6, success=False),
        "false": _task("false", cycle="full", status="approved", files=2, success=True),
        "agree": _task("agree", cycle="agile", status="approved", files=2, success=True),
    }
    for name, data in tasks.items():
        _write(
            project / ".kata" / f"{name}.yaml",
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        )
    return tmp_path


def test_load_records_computes_profile_band_and_recommendation(tmp_path: Path) -> None:
    root = _fixture(tmp_path)
    records, warnings = replay.load_records(root)
    assert not warnings
    assert len(records) == 3
    by_name = {record.task: record for record in records}
    assert by_name["false"].band == "S"
    assert by_name["false"].recommended_cycle == "agile"
    assert by_name["missed"].band == "M"
    assert by_name["missed"].recommended_cycle == "full"


def test_summarize_policy_v1_sees_missed_and_false_escalation(tmp_path: Path) -> None:
    records, _ = replay.load_records(_fixture(tmp_path))
    summary = replay.summarize(records, "policy-v1")
    assert summary.tasks == 3
    assert summary.agreement == 1
    assert summary.missed_escalation == 1
    assert summary.false_escalation == 1
    assert {e["kind"] for e in summary.examples} == {
        "missed-escalation",
        "false-escalation",
    }


def test_by_size_control_uses_bands(tmp_path: Path) -> None:
    records, _ = replay.load_records(_fixture(tmp_path))
    summary = replay.summarize(records, "by-size")
    assert summary.tasks == 3
    assert summary.longer + summary.shorter + summary.agreement == 3


def test_render_markdown_has_policy_table(tmp_path: Path) -> None:
    records, warnings = replay.load_records(_fixture(tmp_path))
    report = replay.build_report(records, warnings, tmp_path)
    texto = replay.render_markdown(report)
    assert "policy-v1" in texto
    assert "Escalonamento perdido" in texto
    assert "proj/missed" in texto
    assert "Tarefas lidas: **3**" in texto


def test_main_writes_the_report(tmp_path: Path) -> None:
    root = _fixture(tmp_path)
    output = tmp_path / "out" / "report.md"
    json_output = tmp_path / "out" / "report.json"
    assert (
        replay.main(
            [
                "--root",
                str(root),
                "--output",
                str(output),
                "--json-output",
                str(json_output),
            ]
        )
        == 0
    )
    assert output.is_file()
    assert json_output.is_file()
    assert "policy-v1" in output.read_text(encoding="utf-8")
    assert '"policies"' in json_output.read_text(encoding="utf-8")
