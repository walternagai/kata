"""Perfil do projeto alvo: superfície de código, stacks e verificação.

O FIT precisa saber se a tarefa vive num projeto de 1 mil ou 186 mil linhas,
se há suíte de teste e qual gate o projeto declara. Sem isso, o mesmo diff de
quatro arquivos recebe a mesma rota em contextos muito diferentes.

O cálculo é deliberadamente conservador: `git ls-files` quando o diretório é
a raiz do repositório; caminhada com exclusões quando não é. Vendor, gerados,
`.kata`, docs e caches ficam fora da contagem. Falha de leitura vira bloco
vazio, nunca exceção que derruba o FIT.
"""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from kata.config import ConfigError, load_verify_config
from kata.sizing import classify_project

CACHE_NAME = "profile.json"
CACHE_VERSION = 1

_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "target",
        "dist",
        "build",
        ".next",
        ".nuxt",
        ".svelte-kit",
        "coverage",
        "htmlcov",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".tox",
        ".cache",
        "__pycache__",
        "vendor",
        "third_party",
        "site-packages",
        ".idea",
        ".vscode",
        ".angular",
        ".turbo",
        ".claude",
        ".opencode",
        ".kata",
        "docs",
        "doc",
        "documentation",
        "paper",
        "manual",
    }
)

_SOURCE_EXT = frozenset(
    {
        ".py",
        ".pyi",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".go",
        ".rs",
        ".java",
        ".kt",
        ".kts",
        ".c",
        ".h",
        ".cpp",
        ".hpp",
        ".cs",
        ".rb",
        ".php",
        ".css",
        ".scss",
        ".sass",
        ".less",
        ".html",
        ".htm",
        ".vue",
        ".svelte",
        ".sql",
        ".sh",
        ".bash",
        ".zsh",
        ".ps1",
        ".lua",
        ".r",
    }
)

_TEST_DIRS = frozenset({"tests", "test", "__tests__", "e2e", "spec"})
_TEST_SUFFIXES = (".test.ts", ".test.tsx", ".test.js", ".test.jsx", ".spec.ts", ".spec.tsx")


def _git_run(cwd: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _git_files(cwd: Path) -> list[str] | None:
    root = _git_run(cwd, "rev-parse", "--show-toplevel")
    if not root or Path(root) != cwd:
        return None
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), "ls-files", "-z"],
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return [part.decode("utf-8", "replace") for part in result.stdout.split(b"\0") if part]


def _excluded(rel: str) -> bool:
    return any(part in _EXCLUDED_DIRS for part in Path(rel).parts)


def _walk_files(cwd: Path) -> list[str]:
    found: list[str] = []
    for root, dirs, files in os.walk(cwd):
        dirs[:] = [name for name in dirs if name not in _EXCLUDED_DIRS]
        for name in files:
            rel = str((Path(root) / name).relative_to(cwd))
            if not _excluded(rel):
                found.append(rel)
    return found


def _is_test(rel: str) -> bool:
    parts = Path(rel).parts
    name = Path(rel).name.lower()
    if any(part in _TEST_DIRS for part in parts[:-1]):
        return True
    if name.startswith("test_") or name.endswith("_test.py") or name.endswith("_test.go"):
        return True
    return name.endswith(_TEST_SUFFIXES) or ".test." in name or ".spec." in name


def _count_lines(path: Path) -> int:
    try:
        if path.stat().st_size > 2_000_000:
            return 0
        data = path.read_bytes()
    except OSError:
        return 0
    if b"\0" in data[:4096]:
        return 0
    return data.count(b"\n") + (0 if data.endswith(b"\n") else 1)


def _stacks(cwd: Path, files: Iterable[str]) -> list[str]:
    names = {Path(rel).name for rel in files}
    stacks: list[str] = []
    if {"pyproject.toml", "setup.py", "requirements.txt"} & names:
        stacks.append("python")
    if "package.json" in names:
        typescript = "tsconfig.json" in names or any(
            Path(rel).suffix.lower() in {".ts", ".tsx"} for rel in files
        )
        stacks.append("typescript" if typescript else "javascript")
    if "go.mod" in names:
        stacks.append("go")
    if "Cargo.toml" in names:
        stacks.append("rust")
    if {"pom.xml", "build.gradle", "build.gradle.kts"} & names:
        stacks.append("java")
    if "Gemfile" in names:
        stacks.append("ruby")
    if "composer.json" in names:
        stacks.append("php")
    return stacks


def _verification(cwd: Path, has_tests: bool, stacks: list[str]) -> dict[str, Any]:
    try:
        config = load_verify_config(cwd)
    except ConfigError:
        return {"verification": "none", "gate": None, "commands_declared": False}
    if config.customizado:
        roles = (config.lint, config.test, config.coverage)
        if all(role is not None for role in roles):
            capability = "full"
        elif any(role is not None for role in roles):
            capability = "partial"
        else:
            capability = "observational"
        return {
            "verification": capability,
            "gate": config.gate,
            "commands_declared": True,
        }
    if stacks and has_tests:
        return {"verification": "partial", "gate": config.gate, "commands_declared": False}
    if stacks:
        return {"verification": "observational", "gate": config.gate, "commands_declared": False}
    return {"verification": "none", "gate": config.gate, "commands_declared": False}


def _cache_path(cwd: Path) -> Path:
    return cwd / ".kata" / CACHE_NAME


def _read_cache(cwd: Path, commit: str) -> dict[str, Any] | None:
    try:
        data = json.loads(_cache_path(cwd).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (
        isinstance(data, dict)
        and data.get("version") == CACHE_VERSION
        and data.get("commit") == commit
        and isinstance(data.get("profile"), dict)
    ):
        return data["profile"]
    return None


def _write_cache(cwd: Path, commit: str, profile: dict[str, Any]) -> None:
    path = _cache_path(cwd)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"version": CACHE_VERSION, "commit": commit, "profile": profile},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def project_profile(cwd: Path | None = None, *, use_cache: bool = True) -> dict[str, Any]:
    """Calcula o perfil do projeto; devolve `{}` se não houver como medir.

    O cache fica em `.kata/profile.json`, chaveado pelo commit do Git. Fora de
    um repositório Git não há cache: o commit não existe, e um perfil velho
    seria pior que recalcular.
    """
    base = (cwd or Path.cwd()).resolve()
    commit = _git_run(base, "rev-parse", "HEAD") or ""
    if use_cache and commit:
        cached = _read_cache(base, commit)
        if cached is not None:
            return cached

    files = _git_files(base)
    if files is None:
        files = _walk_files(base)
    files = [rel for rel in files if not _excluded(rel)]

    prod_files = 0
    prod_loc = 0
    test_files = 0
    for rel in files:
        path = base / rel
        if _is_test(rel):
            test_files += 1
            continue
        ext = path.suffix.lower()
        if ext not in _SOURCE_EXT:
            continue
        prod_files += 1
        prod_loc += _count_lines(path)

    stacks = _stacks(base, files)
    verification = _verification(base, bool(test_files), stacks)
    profile = {
        "profile": classify_project(prod_loc, prod_files),
        "prod_loc": prod_loc,
        "prod_files": prod_files,
        "test_files": test_files,
        "stacks": stacks,
        **verification,
    }
    if commit and use_cache:
        _write_cache(base, commit, profile)
    return profile
