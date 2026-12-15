"""Régua única de dimensionamento de mudanças do kata.

O FIT, o ``kata-agile`` e o JUDGE precisam concordar sobre o que é uma
mudança trivial, pequena, média, grande ou extra. Antes cada um tinha a sua
própria constante (1/10, 5/200 e 10/100), então a mesma tarefa podia ser
"não trivial" no FIT, "agile" no ciclo curto e "trivial tolerada" no JUDGE.

As faixas são deliberadamente simples e auditáveis. O ``classify_change`` é
a função de referência para testes e para a recomendação de rota. O JUDGE usa
a faixa T para a trivialidade estrita e a faixa S para ``trivial_kind: borda``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Literal

SizingBand = Literal["T", "S", "M", "L", "XL"]
ProjectBand = Literal["S", "M", "L", "XL"]

# Contexto do projeto: mesmos cortes da análise de ~/dev/ninja-apps.
PROJECT_SMALL_MAX_LOC = 5_000
PROJECT_SMALL_MAX_FILES = 30
PROJECT_MEDIUM_MAX_LOC = 20_000
PROJECT_MEDIUM_MAX_FILES = 100
PROJECT_LARGE_MAX_LOC = 60_000
PROJECT_LARGE_MAX_FILES = 250

# Limite do triviality gate: 1 arquivo e menos de 10 linhas.
TRIVIAL_MAX_FILES = 1
TRIVIAL_MAX_LINES = 10

# Régua de `fit.change.lines` desde a 0.20.0: adições + remoções do
# `git diff --numstat` (binário = TRIVIAL_MAX_LINES). A 0.19 gravava só
# adições sem marca nenhuma (R15-7); tarefa sem `lines_metric` é de antes.
LINES_METRIC = "numstat"

# Limite C-S/C-M confirmado para o kata-agile: até 5 arquivos e 200 linhas.
SMALL_MAX_FILES = 5
SMALL_MAX_LINES = 200

# Faixas seguintes, usadas pela recomendação de rota e pelo roadmap.
MEDIUM_MAX_FILES = 15
MEDIUM_MAX_LINES = 600
LARGE_MAX_FILES = 30
LARGE_MAX_LINES = 1500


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


def trivial_admits(kind: str, band: str, reason: str) -> bool:
    """A faixa medida sustenta a alegação de trivialidade?

    Regra única do VERIFY (escalation guard) e do JUDGE (triviality_claim),
    R14-3: o guard recusava `trivial_kind: borda` na faixa S que o FIT, o
    JUDGE e o migrador aceitam. `strict` (ou valor desconhecido) só admite T;
    `borda` admite também S, desde que `fit.reason` justifique a borda.
    """
    if band == "T":
        return True
    return kind == "borda" and band == "S" and bool(reason.strip())


def classify_project(prod_loc: int, prod_files: int) -> ProjectBand:
    """Classifica o contexto do projeto em S, M, L ou XL.

    Diferente de `classify_change`, aqui os limites são de superfície de
    código de produção, não de diff. O perfil ajusta o custo de exploração e
    os promotores de risco; não escolhe o ciclo sozinho.
    """
    if prod_loc <= PROJECT_SMALL_MAX_LOC and prod_files <= PROJECT_SMALL_MAX_FILES:
        return "S"
    if prod_loc <= PROJECT_MEDIUM_MAX_LOC and prod_files <= PROJECT_MEDIUM_MAX_FILES:
        return "M"
    if prod_loc <= PROJECT_LARGE_MAX_LOC and prod_files <= PROJECT_LARGE_MAX_FILES:
        return "L"
    return "XL"


# Flags que exigem ciclo completo mesmo quando o diff é pequeno. A lista é
# intencionalmente curta: auth, schema/migração, deploy/infra e contrato de
# API são as mudanças em que um erro pequeno tem alcance grande.
HIGH_RISK_FLAGS = frozenset({"auth", "schema", "deploy", "api"})

_RISK_PATTERNS = {
    "auth": re.compile(
        r"(^|/)(auth|login|logout|session|security|permission|rbac|oauth|jwt|password|token)"
        r"(/|\.|_|$)",
        re.IGNORECASE,
    ),
    "schema": re.compile(
        r"(^|/)(migration|migrations|alembic|schema)(/|\.|_|$)",
        re.IGNORECASE,
    ),
    # `.github/workflows/` e `.env*` entram em deploy (R14-5): um workflow de
    # release publica, e um `.env.production` muda o ambiente — nenhum dos dois
    # tinha "deploy" no nome e passavam como mudança comum.
    "deploy": re.compile(
        r"(^|/)(dockerfile|docker-compose|compose|nginx|deploy|terraform|k8s|helm|infra"
        r"|\.github/workflows|\.env)"
        r"(/|\.|_|$)",
        re.IGNORECASE,
    ),
    "api": re.compile(
        r"(^|/)(openapi|swagger|api/contract|contract)(/|\.|_|$)",
        re.IGNORECASE,
    ),
}


# Documentação não carrega risco estrutural pelo nome: `docs/contract.md` ou
# `docs/auth.md` descrevem o contrato, não o alteram (R14-5).
_DOC_SUFFIXES = frozenset({".md", ".rst", ".txt", ".adoc"})


def detect_risk_flags(paths: Iterable[str]) -> list[str]:
    """Marca caminhos que exigem ciclo completo por risco estrutural.

    A detecção é heurística por nome de arquivo/diretório, não uma análise
    semântica. Ela existe para impedir que uma mudança de 1 arquivo em auth
    ou migração seja tratada como trivial; o usuário ainda pode declarar
    `fit.change.risk_flags` manualmente. Arquivos de documentação ficam de
    fora; um falso positivo restante se renuncia com `fit.change.risk_waived`
    (ver `effective_risk_flags`).
    """
    flags: set[str] = set()
    for path in paths:
        normalizado = str(path).replace("\\", "/")
        if PurePosixPath(normalizado).suffix.lower() in _DOC_SUFFIXES:
            continue
        for flag, pattern in _RISK_PATTERNS.items():
            if pattern.search(normalizado):
                flags.add(flag)
    return sorted(flags)


def risk_waivers(waived: object) -> dict[str, str]:
    """Renúncias válidas de `fit.change.risk_waived`: {flag: motivo}.

    Formato: lista de mapas `{flag, reason}`. YAML à mão é aceito sem
    traceback: entrada que não é mapa, flag fora de HIGH_RISK_FLAGS ou motivo
    vazio simplesmente não renuncia nada — a flag continua valendo.
    """
    if not isinstance(waived, list):
        return {}
    renuncias: dict[str, str] = {}
    for item in waived:
        if not isinstance(item, dict):
            continue
        flag = str(item.get("flag") or "")
        motivo = str(item.get("reason") or "").strip()
        if flag in HIGH_RISK_FLAGS and motivo:
            renuncias[flag] = motivo
    return renuncias


def effective_risk_flags(change: object) -> list[str]:
    """Flags de risco que ainda valem depois das renúncias declaradas (R14-5).

    `risk_flags` guarda o que foi detectado ou declarado — a verdade medida;
    `risk_waived` registra a decisão explícita de que uma flag é falso
    positivo, com motivo. Sem a renúncia, a detecção era reunida a cada
    medição e um typo em `docs/contract.md` nunca passava por rota curta. A
    renúncia aparece no `--report` e no `--audit`; não é silenciosa.
    """
    if not isinstance(change, dict):
        return []
    flags = change.get("risk_flags")
    if not isinstance(flags, list):
        return []
    renunciadas = risk_waivers(change.get("risk_waived"))
    return sorted({str(f) for f in flags} - set(renunciadas))


def risk_requires_full(flags: Iterable[str] | None, cycle: str) -> bool:
    """True quando uma rota curta não pode cobrir as flags de risco."""
    if cycle not in {"trivial", "agile"}:
        return False
    return bool(set(flags or ()) & HIGH_RISK_FLAGS)
