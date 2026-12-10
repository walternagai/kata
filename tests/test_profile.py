"""Perfil do projeto alvo — contagem, verificação e cache por commit."""

from __future__ import annotations

from pathlib import Path

from kata import profile as profile_mod


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_profile_counts_production_and_tests_without_vendor(tmp_path: Path) -> None:
    _write(tmp_path / "src" / "app.py", "a = 1\nb = 2\nc = 3\n")
    _write(tmp_path / "tests" / "test_app.py", "def test_x():\n    assert True\n")
    _write(tmp_path / "docs" / "README.md", "documentação\n")
    _write(tmp_path / "node_modules" / "x" / "index.js", "console.log(1)\n")
    _write(tmp_path / ".venv" / "lib.py", "x = 1\n")

    data = profile_mod.project_profile(tmp_path, use_cache=False)

    assert data["prod_files"] == 1
    assert data["prod_loc"] == 3
    assert data["test_files"] == 1
    assert data["profile"] == "S"
    assert data["stacks"] == []
    assert data["verification"] == "none"
    assert data["commands_declared"] is False


def test_profile_reads_declared_verification(tmp_path: Path) -> None:
    _write(tmp_path / "pyproject.toml", "[project]\nname = 'x'\n")
    _write(tmp_path / "src" / "app.py", "a = 1\n")
    _write(tmp_path / "tests" / "test_app.py", "def test_x():\n    assert True\n")
    _write(
        tmp_path / ".kata" / "config.yaml",
        "verify:\n"
        "  lint: ruff check src tests\n"
        "  test: pytest tests\n"
        "  coverage: pytest tests --cov=src\n"
        "  gate: 80\n",
    )

    data = profile_mod.project_profile(tmp_path, use_cache=False)

    assert data["stacks"] == ["python"]
    assert data["verification"] == "full"
    assert data["gate"] == 80.0
    assert data["commands_declared"] is True


def test_profile_marks_partial_when_only_lint_is_declared(tmp_path: Path) -> None:
    _write(tmp_path / "pyproject.toml", "[project]\nname = 'x'\n")
    _write(tmp_path / "src" / "app.py", "a = 1\n")
    _write(tmp_path / ".kata" / "config.yaml", "verify:\n  lint: ruff check src\n")

    data = profile_mod.project_profile(tmp_path, use_cache=False)

    assert data["verification"] == "partial"
    assert data["commands_declared"] is True


def test_profile_cache_is_invalidated_by_commit(tmp_path: Path, monkeypatch) -> None:
    _write(tmp_path / "src" / "app.py", "a = 1\n")
    monkeypatch.setattr(profile_mod, "_git_files", lambda cwd: ["src/app.py"])
    monkeypatch.setattr(
        profile_mod,
        "_git_run",
        lambda cwd, *args: "abc" if args == ("rev-parse", "HEAD") else None,
    )

    first = profile_mod.project_profile(tmp_path)
    assert first["prod_loc"] == 1

    _write(tmp_path / "src" / "app.py", "a = 1\nb = 2\n")
    cached = profile_mod.project_profile(tmp_path)
    assert cached["prod_loc"] == 1

    monkeypatch.setattr(
        profile_mod,
        "_git_run",
        lambda cwd, *args: "def" if args == ("rev-parse", "HEAD") else None,
    )
    fresh = profile_mod.project_profile(tmp_path)
    assert fresh["prod_loc"] == 2
