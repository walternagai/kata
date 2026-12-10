"""Contrato da régua única de dimensionamento.

O FIT, o kata-agile e o JUDGE precisam concordar sobre a mesma faixa. Este
teste fixa as bordas confirmadas (1/10, 5/200, 15/600, 30/1500) para que uma
mudança futura não reintroduza três réguas divergentes.
"""

from __future__ import annotations

import pytest

from kata.fit import is_trivial
from kata.sizing import (
    JUDGE_TRIVIAL_MAX_FILES,
    JUDGE_TRIVIAL_MAX_LINES,
    TRIVIAL_MAX_FILES,
    TRIVIAL_MAX_LINES,
    classify_change,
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


def test_judge_tolerance_is_explicit_and_separate_from_the_trivial_gate() -> None:
    """A tolerância do JUDGE é transitória e maior que o FIT; o P0-2 a troca
    por `trivial_kind: borda`. Até lá, ela fica declarada, não escondida."""
    assert JUDGE_TRIVIAL_MAX_FILES >= TRIVIAL_MAX_FILES
    assert JUDGE_TRIVIAL_MAX_LINES >= TRIVIAL_MAX_LINES
