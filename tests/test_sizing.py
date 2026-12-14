"""Contrato da régua única de dimensionamento.

O FIT, o kata-agile e o JUDGE precisam concordar sobre a mesma faixa. Este
teste fixa as bordas confirmadas (1/10, 5/200, 15/600, 30/1500) para que uma
mudança futura não reintroduza três réguas divergentes.
"""

from __future__ import annotations

import pytest

from kata.fit import is_trivial
from kata.sizing import (
    TRIVIAL_MAX_FILES,
    TRIVIAL_MAX_LINES,
    classify_change,
    classify_project,
    detect_risk_flags,
    effective_risk_flags,
    risk_requires_full,
    trivial_admits,
)


@pytest.mark.parametrize(
    ("files", "lines", "band"),
    [
        (0, 0, "T"),
        (1, 9, "T"),
        (1, 10, "S"),
        (2, 0, "S"),
        (5, 200, "S"),
        (6, 200, "M"),
        (5, 201, "M"),
        (15, 600, "M"),
        (16, 600, "L"),
        (15, 601, "L"),
        (30, 1500, "L"),
        (31, 1500, "XL"),
        (30, 1501, "XL"),
    ],
)
def test_classify_change_boundaries(files: int, lines: int, band: str) -> None:
    assert classify_change(files, lines) == band


def test_is_trivial_uses_the_shared_trivial_band() -> None:
    assert is_trivial(["a.py"], TRIVIAL_MAX_LINES - 1)
    assert not is_trivial(["a.py"], TRIVIAL_MAX_LINES)
    assert not is_trivial(["a.py", "b.py"], 1)
    assert TRIVIAL_MAX_FILES == 1


def test_borda_stops_at_the_small_band_not_at_the_medium_band() -> None:
    """A borda aceita C-S; C-M já é fraude, como o JUDGE verifica."""
    assert classify_change(5, 200) == "S"
    assert classify_change(6, 200) == "M"


@pytest.mark.parametrize(
    ("kind", "band", "reason", "admite"),
    [
        ("strict", "T", "", True),
        ("strict", "S", "justificada", False),
        ("borda", "S", "placeholders sem comportamento", True),
        ("borda", "S", "   ", False),
        ("borda", "M", "justificada", False),
        ("desconhecido", "S", "justificada", False),
    ],
)
def test_trivial_admits_e_a_regra_do_guard_e_do_juiz(
    kind: str, band: str, reason: str, admite: bool
) -> None:
    """R14-3: uma regra só para o escalation guard e o triviality_claim."""
    assert trivial_admits(kind, band, reason) is admite


@pytest.mark.parametrize(
    ("path", "flag"),
    [
        ("src/auth/login.py", "auth"),
        ("backend/app/security/token.py", "auth"),
        ("migrations/0002_user.sql", "schema"),
        ("alembic/versions/x.py", "schema"),
        ("deploy/nginx.conf", "deploy"),
        ("Dockerfile", "deploy"),
        ("docs/openapi.yaml", "api"),
        ("api/contract/v1.json", "api"),
    ],
)
def test_detect_risk_flags_by_path(path: str, flag: str) -> None:
    assert flag in detect_risk_flags([path])


def test_risk_flags_do_not_match_tokenizer_or_ordinary_file() -> None:
    assert detect_risk_flags(["src/tokenizer.py", "src/helpers.py"]) == []


def test_short_cycle_cannot_cover_a_high_risk_flag() -> None:
    assert risk_requires_full(["auth"], "agile")
    assert risk_requires_full(["schema"], "trivial")
    assert not risk_requires_full(["auth"], "full")
    assert not risk_requires_full([], "agile")


@pytest.mark.parametrize(
    ("prod_loc", "prod_files", "band"),
    [
        (0, 0, "S"),
        (5_000, 30, "S"),
        (5_001, 30, "M"),
        (20_000, 100, "M"),
        (20_001, 100, "L"),
        (60_000, 250, "L"),
        (60_001, 250, "XL"),
        (60_000, 251, "XL"),
    ],
)
def test_classify_project_boundaries(prod_loc: int, prod_files: int, band: str) -> None:
    assert classify_project(prod_loc, prod_files) == band


@pytest.mark.parametrize(
    ("path", "flags"),
    [
        ("docs/contract.md", []),
        ("docs/auth.rst", []),
        (".github/workflows/release.yml", ["deploy"]),
        (".env.production", ["deploy"]),
        (".env", ["deploy"]),
        (".envrc", []),
        ("docs/openapi.yaml", ["api"]),
    ],
)
def test_risco_ignora_documentacao_e_ve_workflow_e_env(path: str, flags: list[str]) -> None:
    """R14-5: doc descreve o contrato, não o altera; workflow e .env mudam ambiente."""
    assert detect_risk_flags([path]) == flags


@pytest.mark.parametrize(
    ("waived", "efetivas"),
    [
        ([{"flag": "auth", "reason": "token_count é NLP, não credencial"}], ["schema"]),
        ([{"flag": "auth", "reason": "  "}], ["auth", "schema"]),
        ([{"flag": "infra", "reason": "fora do conjunto"}], ["auth", "schema"]),
        (["auth"], ["auth", "schema"]),
        ("auth", ["auth", "schema"]),
        (None, ["auth", "schema"]),
    ],
)
def test_renuncia_so_vale_com_flag_conhecida_e_motivo(waived, efetivas) -> None:
    """Renúncia malformada não renuncia nada: a flag continua valendo."""
    change = {"risk_flags": ["auth", "schema"], "risk_waived": waived}
    assert effective_risk_flags(change) == efetivas
