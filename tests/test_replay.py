"""Replay sombra do roteamento — leitura, comparação e relatório."""

from __future__ import annotations

import subprocess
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


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _projeto_git(tmp_path: Path) -> tuple[Path, str, str]:
    """Projeto com uma tarefa carimbada: 1 arquivo declarado, 8 alterados."""
    project = tmp_path / "proj"
    _write(project / "src" / "app.py", "a = 1\n")
    _write(project / "tests" / "test_app.py", "def test_x():\n    assert True\n")
    _git(project.parent, "init", "-q", str(project))
    _git(project, "config", "user.email", "t@t")
    _git(project, "config", "user.name", "t")
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "base")
    base = _git(project, "rev-parse", "HEAD")
    for i in range(8):
        _write(project / "src" / f"m{i}.py", "".join(f"X{j} = {j}\n" for j in range(50)))
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "trabalho")
    return project, base, _git(project, "rev-parse", "HEAD")


def test_faixa_vem_do_git_quando_a_janela_fecha(tmp_path: Path) -> None:
    """O replay v1 só via `surgical.files` (1 arquivo → T). A janela real
    tem 8 arquivos e 400 linhas → M, e a política recomenda o ciclo completo."""
    project, base, end = _projeto_git(tmp_path)
    carimbada = _task("carimbada", cycle="agile", status="approved", files=1, success=True)
    carimbada.update({"base_commit": base, "approved_commit": end})
    sem_carimbo = _task("sem-carimbo", cycle="agile", status="approved", files=1, success=True)
    sem_carimbo["base_commit"] = base
    for name, data in {"carimbada": carimbada, "sem-carimbo": sem_carimbo}.items():
        _write(project / ".kata" / f"{name}.yaml", yaml.safe_dump(data, allow_unicode=True))

    records, _ = replay.load_records(tmp_path)
    by_name = {record.task: record for record in records}

    assert (by_name["carimbada"].size_source, by_name["carimbada"].files) == ("git", 8)
    assert (by_name["carimbada"].lines, by_name["carimbada"].band) == (400, "M")
    assert (by_name["sem-carimbo"].size_source, by_name["sem-carimbo"].band) == ("surgical", "T")

    report = replay.build_report(records, [], tmp_path)
    assert report["size_sources"] == {"git": 1, "surgical": 1}
    sempre_full = next(p for p in report["policies_git"] if p["policy"] == "always-full")
    assert sempre_full["tasks"] == 1
    assert "medidas no git: **1**" in replay.render_markdown(report)


def test_vizinha_carimbada_sai_da_janela_compartilhada(tmp_path: Path) -> None:
    """R15-2: duas tarefas abertas no mesmo base_commit. A janela da segunda
    contém o commit da primeira; os arquivos dela saem, e o relatório conta a
    tarefa ajustada."""
    project, base, vizinha_end = _projeto_git(tmp_path)
    _write(project / "src" / "app.py", "a = 2\n")
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "segunda")
    segunda_end = _git(project, "rev-parse", "HEAD")
    vizinha = _task("vizinha", cycle="full", status="approved", files=8, success=True)
    vizinha.update({"base_commit": base, "approved_commit": vizinha_end})
    segunda = _task("segunda", cycle="agile", status="approved", files=1, success=True)
    segunda.update({"base_commit": base, "approved_commit": segunda_end})
    for name, data in {"vizinha": vizinha, "segunda": segunda}.items():
        _write(project / ".kata" / f"{name}.yaml", yaml.safe_dump(data, allow_unicode=True))

    records, _ = replay.load_records(tmp_path)
    by_name = {record.task: record for record in records}

    segunda_r = by_name["segunda"]
    assert (segunda_r.files, segunda_r.lines, segunda_r.band) == (1, 2, "T")
    assert segunda_r.neighbor_subtracted == 8
    # A vizinha mede o próprio trabalho: o próprio carimbo não a subtrai.
    assert (by_name["vizinha"].files, by_name["vizinha"].lines) == (8, 400)

    report = replay.build_report(records, [], tmp_path)
    assert report["neighbor_adjusted"] == 1
    assert "vizinhas carimbadas subtraídos: **1**" in replay.render_markdown(report)
