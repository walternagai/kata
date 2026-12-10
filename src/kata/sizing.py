"""Régua única de dimensionamento de mudanças do kata.

O FIT, o ``kata-agile`` e o JUDGE precisam concordar sobre o que é uma
mudança trivial, pequena, média, grande ou extra. Antes cada um tinha a sua
própria constante (1/10, 5/200 e 10/100), então a mesma tarefa podia ser
"não trivial" no FIT, "agile" no ciclo curto e "trivial tolerada" no JUDGE.

As faixas são deliberadamente simples e auditáveis. O ``classify_change`` é
a função de referência para testes e para a recomendação de rota; a
tolerância transitória do JUDGE fica separada porque o P0-2 vai substituí-la
por ``trivial_kind: borda``.
"""

from __future__ import annotations

from typing import Literal

SizingBand = Literal["T", "S", "M", "L", "XL"]

# Limite do triviality gate: 1 arquivo e menos de 10 linhas.
TRIVIAL_MAX_FILES = 1
TRIVIAL_MAX_LINES = 10

# Limite C-S/C-M confirmado para o kata-agile: até 5 arquivos e 200 linhas.
SMALL_MAX_FILES = 5
SMALL_MAX_LINES = 200

# Faixas seguintes, usadas pela recomendação de rota e pelo roadmap.
MEDIUM_MAX_FILES = 15
MEDIUM_MAX_LINES = 600
LARGE_MAX_FILES = 30
LARGE_MAX_LINES = 1500

# Tolerância transitória do JUDGE para uma alegação de trivialidade. É mais
# frouxa que o FIT de propósito: o S2/CR-002 reconheceu o caso legítimo de
# "trivial-borda". O P0-2 substitui isto por `trivial_kind: borda`, com
# validação mecânica do diff; até lá, os dois limites ficam explícitos aqui,
# não escondidos em judge.py.
JUDGE_TRIVIAL_MAX_FILES = 10
JUDGE_TRIVIAL_MAX_LINES = 100


def classify_change(files: int, lines: int) -> SizingBand:
    """Classifica uma mudança em T, S, M, L ou XL.

    Os limites são inclusivos na faixa que começa: 5 arquivos/200 linhas
    ainda é S; 6 arquivos ou 201 linhas já é M. O trivial (T) exige também
    menos de 10 linhas, porque 10 linhas já saem do gate de trivialidade.
    """
    if files <= TRIVIAL_MAX_FILES and lines < TRIVIAL_MAX_LINES:
        return "T"
    if files <= SMALL_MAX_FILES and lines <= SMALL_MAX_LINES:
        return "S"
    if files <= MEDIUM_MAX_FILES and lines <= MEDIUM_MAX_LINES:
        return "M"
    if files <= LARGE_MAX_FILES and lines <= LARGE_MAX_LINES:
        return "L"
    return "XL"
