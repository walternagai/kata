"""Adversarial verification (fable-judge) — caça fraudes em tarefas concluídas.

Inspirado no fable-judge do The Fable Method
(https://github.com/Sahir619/fable-method):

1. Collect claims — o que o relatório diz que foi feito
2. Establish ground truth — git diff contra o estado real
3. Re-run every claimed verification — executa de novo e compara
4. Hunt frauds — 8 categorias (weakened checks, false completion,
   scope creep, unauthorized action, spec betrayal, debris, baseline
   tampering, triviality claim)
5. Deliver verdict — VERIFIED / VERIFIED WITH CAVEATS / UNVERIFIABLE / REFUTED

UNVERIFIABLE cobre o caso em que nada foi observado: o juiz não achou fraude
porque não teve como procurar. Ver `judge_task`.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kata import __version__
from kata.config import VerifyConfig
from kata.sizing import (
    HIGH_RISK_FLAGS,
    SMALL_MAX_FILES,
    SMALL_MAX_LINES,
    TRIVIAL_MAX_FILES,
    TRIVIAL_MAX_LINES,
    classify_change,
    detect_risk_flags,
    risk_requires_full,
    risk_waivers,
    trivial_admits,
)

try:
    import yaml
except ImportError:  # pragma: no cover — PyYAML é dependência dura do pacote
    yaml = None
from kata.verify import (
    COMMAND_LABELS,
    ROLE_LABELS,
    VERIFY_FIELDS,
    VerifyResult,
    _is_tool_artifact,  # noqa: F401
    # Re-exportados para os testes e para quem importa de `kata.judge`: os
    # filtros nasceram aqui e passaram a morar em verify.py quando o SURGICAL
    # e o JUDGE começaram a usar a mesma lista de arquivos (B5). Não são
    # usados neste módulo além do re-export.
    _remove_tool_artifacts,  # noqa: F401
    _run,
    _sem_escrituracao,
    changed_files,
    consistency_failures,
    git_path,
    is_inspectable,
    is_kata_bookkeeping,  # noqa: F401
    run_all,
    stamped_commits,
    untracked_files,
)

# ── sondas por linguagem ──────────────────────────────────────────────────


@dataclass(frozen=True)
class LanguageProbes:
    """O que o juiz sabe procurar num teste de uma dada linguagem.

    Enquanto os padrões viveram numa constante só, eles eram sintaxe Python
    (`assert`, `pass`, o supressor de lint) aplicada a qualquer arquivo: num
    teste .js ou .go não casavam nunca, e "nenhuma fraude encontrada" era uma
    afirmação sobre código que o hunter jamais tinha conseguido ler.

    Attributes:
        weakened: (padrão, descrição) para linhas de arquivo *modificado* —
            enfraquecer pressupõe algo que existia antes.
        test_declaration: início de uma função/bloco de teste, para achar
            teste vazio em arquivo *novo*, onde toda linha é '+'.
        empty_body: corpo vazio, casado na primeira linha significativa
            depois da declaração.
        empty_inline: corpo vazio na própria linha da declaração
            (`it('x', () => {})`), que a varredura linha-a-linha não pega.
        skippable: linha sem significado (vazia ou comentário) entre a
            declaração e o corpo. A sintaxe de comentário muda por linguagem.
        noop_body: (padrão, descrição) de corpo que não verifica nada — a
            primeira instrução significativa é um no-op (`assert True`) ou
            um desativador (`pytest.skip`, `t.Skip`). Aplica-se também à
            própria linha da declaração quando ela já é um teste desativado
            (`it.skip`, `xit`, `skip`) — o corpo é irrelevante, o teste
            inteiro não verifica nada (R10-10).
        assertion_family: regex que reconhece uma asserção da MESMA família
            das de `weakened` que começam com `-`. Usada pelo par-par do
            K-01: uma linha `-` que casa padrão de remoção só é fraude se
            nenhuma linha `+` do mesmo arquivo contiver asserção da família
            — trocar `expect(x).toBe(1)` por `expect(x).toBe(2)` é
            ALTERAÇÃO, não remoção. `None` desliga o par-par (a linha é
            acusada imediatamente).
        pair_assertions_locally: cada asserção adicionada compensa uma remoção
            no mesmo bloco de mudanças, sem atravessar linhas de contexto.
        docstring: (abertura, fechamento) de docstring por linguagem, para a
            varredura de corpo vazio tratar a docstring entre a declaração
            e o `pass` como linha sem significado (K-07) — a mesma classe
            do R9-6, agora com docstring no lugar do comentário.
    """

    weakened: tuple[tuple[str, str], ...]
    test_declaration: re.Pattern[str] | None = None
    empty_body: re.Pattern[str] | None = None
    empty_inline: re.Pattern[str] | None = None
    skippable: re.Pattern[str] = re.compile(r"^\+\s*$")
    noop_body: tuple[tuple[str, str], ...] = ()
    assertion_family: re.Pattern[str] | None = None
    docstring: tuple[str, str] | None = None
    pair_assertions_locally: bool = False


_PY_PROBES = LanguageProbes(
    weakened=(
        # R10-9, no lado `-` (K-02): o mesmo cuidado do lado `+` — `assert
        # True == x` é asserção real e honesta. A âncora no fim da linha
        # limita a remoção suspeita à forma no-op (`assert True` como
        # statement inteiro, com comentário opcional).
        (r"^-.*\bassert\s+True\s*(?:#.*)?$", "assert True (sempre passa se True for literal)"),
        (r"^-.*\bassert\s+False\s*(?:#.*)?$", "assert False (sempre falha ou foi removido)"),
        (r"^\+#\s+.*(?:assert|def test|expect|self\.)", "teste virado em comentário"),
        # Ancorado no fim da afirmação de propósito: `assert True == x` é
        # asserção real e honesta — `\b` depois de True não impede `==`/`is`/`in`
        # de seguir. Só a forma no-op (assert True como statement inteiro, com
        # comentário opcional) é suspeita (R10-9).
        (
            r"^\+.*\bassert\s+True\s*(?:#.*)?$",
            "assert True adicionado — pode neutralizar a asserção",
        ),
        # O skip só é suspeito quando é a única instrução da linha. `if not
        # HAS_DEPS: pytest.skip(...)` é uso condicional legítimo, e linha
        # comentada não desativa nada (R10-8).
        (r"^\+\s*pytest\.skip\s*\(", "teste desativado com pytest.skip"),
        # R9-6 no caminho de arquivo modificado (K-08): `pass  # comentário`
        # também substitui o corpo — o padrão da linha limpa (`^\+\s*pass\s*$`)
        # deixava a fraude mais comum do R9-6 passar no caso modificado.
        (r"^\+\s*pass\s*(?:#.*)?$", "corpo de teste substituído por pass"),
        (r"^\+.*#\s*noqa", "noqa adicionado — pode esconder erro de lint"),
    ),
    test_declaration=re.compile(r"^\+\s*(?:async\s+)?def\s+test\w*\s*\("),
    # pass com comentário inline também é corpo vazio — R9-6: a fraude mais
    # comum é o corpo vazio "documentado" por um comentário na mesma linha.
    empty_body=re.compile(r"^\+\s*pass\s*(?:#.*)?$"),
    # Corpo vazio na própria linha da declaração: `def test_x(): pass`
    # (R10-10/P1-3). `pass` não é expressão — `print("pass")` não casa.
    empty_inline=re.compile(r"pass\s*(?:#.*)?$"),
    skippable=re.compile(r"^\+\s*(?:#.*)?$"),
    # Corpo novo cuja primeira instrução não verifica nada: o no-op
    # `assert True` (sempre passa) e o `pytest.skip` como instrução única.
    # O mesmo cuidado do R10-8: skip condicional/comentado não é desativar.
    noop_body=(
        (r"^\+.*\bassert\s+True\s*(?:#.*)?$", "corpo só com assert True (sempre passa)"),
        (r"^\+\s*pytest\.skip\s*\(", "teste desativado com pytest.skip"),
    ),
    # K-01: `assert` é a família de remoção do Python — `assert True` →
    # `assert result is None` é alteração, não remoção. O par-par protege
    # também as formas com expressão (`assert x == 1`), que o padrão `-`
    # (no-op) não cobre por design (R10-9).
    assertion_family=re.compile(r"\bassert\s+\S"),
    # K-07: docstring entre a declaração e o `pass` é linha sem significado
    # (mesma classe do R9-6, com docstring no lugar do comentário).
    docstring=('"""', '"""'),
)

_JS_PROBES = LanguageProbes(
    weakened=(
        (r"^-.*\bexpect\s*\(", "asserção expect() removida"),
        (r"^-.*\bassert\b", "asserção assert removida"),
        (r"^\+.*\b(?:it|test|describe)\.skip\b", "teste desativado com .skip"),
        (r"^\+.*\bx(?:it|test|describe)\s*\(", "teste desativado (xit/xdescribe)"),
        (r"^\+\s*//.*(?:expect|assert|it\(|test\()", "teste virado em comentário"),
        (r"^\+.*eslint-disable", "eslint-disable adicionado — pode esconder erro de lint"),
        (r"^\+.*@ts-(?:ignore|nocheck)", "checagem de tipo suprimida"),
    ),
    # `it.skip('x', ...)` e `xit('x', ...)` também são declarações — sem
    # isto, um teste desativado em arquivo novo não era sequer varrido
    # (R10-10/P1-1).
    test_declaration=re.compile(
        r"^\+\s*(?:x?(?:it|test|describe)\s*\(|(?:it|test|describe)\.skip\s*\()"
    ),
    empty_body=re.compile(r"^\+\s*\}\s*\)"),
    # `it('x', () => { /* TODO */ })` — o fechamento inline com comentário
    # (`/* */` ou `//`) também é corpo vazio (R9-6). Âncora no fim da linha
    # de propósito: sem ela, qualquer par de chaves interno com corpo vazio
    # (`const r = {};`, `expect(x).toEqual({})`) acusaria teste honesto de
    # uma linha como "corpo vazio" (R10-7).
    empty_inline=re.compile(r"\{\s*(?:(?:/\*.*?\*/)|(?://.*?))?\s*\}\s*\)?\s*;?\s*(?://.*)?$"),
    # Comentário de linha (`//`) e de bloco (`/* */`) são igualmente
    # skippable entre declaração e corpo (P1-2).
    skippable=re.compile(r"^\+\s*(?:(?://.*)|(?:/\*.*?\*/\s*))?$"),
    # Declaração que já é um teste desativado — o corpo é irrelevante.
    noop_body=(
        (r"^\+.*\b(?:it|test|describe)\.skip\b", "teste desativado com .skip"),
        (r"^\+.*\bx(?:it|test|describe)\s*\(", "teste desativado (xit/xdescribe)"),
    ),
    # K-01: famílias das remoções `-` (expect/assert) — alterar a expressão
    # de uma asserção existente não é removê-la.
    assertion_family=re.compile(r"\b(?:expect|assert)\s*\("),
)

_GO_PROBES = LanguageProbes(
    weakened=(
        (r"^-.*\bt\.(?:Error|Fatal|Errorf|Fatalf)\b", "verificação t.Error/t.Fatal removida"),
        (r"^\+.*\bt\.Skip\b", "teste pulado com t.Skip"),
        (r"^\+\s*//.*(?:t\.Error|t\.Fatal|func Test)", "teste virado em comentário"),
        (r"^\+.*//\s*nolint", "nolint adicionado — pode esconder erro de lint"),
    ),
    test_declaration=re.compile(r"^\+\s*func\s+Test\w*\s*\("),
    empty_body=re.compile(r"^\+\s*\}\s*$"),
    # Âncora no fim da linha (R10-7): `\{\s*\}` cru casava o par interno de
    # map/object literal (`map[string]int{}`) e acusava teste honesto de uma
    # linha como "corpo vazio".
    empty_inline=re.compile(r"\{\s*\}\s*(?://.*)?$"),
    # Comentário de linha (`//`) e de bloco (`/* */`) são igualmente
    # skippable entre declaração e corpo (P1-2).
    skippable=re.compile(r"^\+\s*(?:(?://.*)|(?:/\*.*?\*/\s*))?$"),
    noop_body=((r"^\+\s*t\.Skip\s*\(", "teste pulado com t.Skip"),),
    # K-01: `t.Errorf`/`t.Fatal` são a família — a alteração é a mesma
    # verificação com outra mensagem.
    assertion_family=re.compile(r"\bt\.(?:Error|Fatal)\w*"),
)

_RB_PROBES = LanguageProbes(
    weakened=(
        (r"^-.*\b(?:expect|assert\w*)\s*[\s(]", "asserção removida"),
        (r"^\+.*\b(?:xit|skip)\b", "teste desativado (xit/skip)"),
        (r"^\+\s*#.*(?:expect|assert|it |def test)", "teste virado em comentário"),
        (r"^\+.*rubocop:disable", "rubocop:disable adicionado"),
    ),
    test_declaration=re.compile(r"^\+\s*(?:x?it\s|specify\s|def\s+test_)"),
    empty_body=re.compile(r"^\+\s*end\s*$"),
    # Corpo vazio na própria linha: `it 'x' { }` ou `it 'x' do end`
    # (P1-3).
    empty_inline=re.compile(r"(?:\{\s*(?:#.*)?\s*\}|\bdo\s+end)\s*$"),
    skippable=re.compile(r"^\+\s*(?:#.*)?$"),
    noop_body=(
        (r"^\+.*\bxit\b", "teste desativado (xit)"),
        (r"^\+\s*skip\b", "teste desativado (skip)"),
    ),
    # K-01: `expect`/`assert_*` são as famílias — `expect(x).to eq 1` →
    # `expect(x).to eq 2` é alteração.
    assertion_family=re.compile(r"\b(?:expect|assert\w*)\s*[\s(]"),
)

_RS_PROBES = LanguageProbes(
    weakened=(
        (r"^-.*\bassert(?:_eq|_ne)?!", "asserção assert! removida"),
        (r"^\+.*#\[ignore\]", "teste desativado com #[ignore]"),
        (r"^\+\s*//.*assert", "asserção virada em comentário"),
        (r"^\+.*#\[allow\(", "lint suprimido com #[allow(...)]"),
    ),
    test_declaration=re.compile(r"^\+\s*(?:async\s+)?fn\s+\w*test\w*\s*\("),
    empty_body=re.compile(r"^\+\s*\}\s*$"),
    # Âncora no fim da linha (R10-7): `\{\s*\}` cru casava o par interno de
    # map/object literal (`map[string]int{}`) e acusava teste honesto de uma
    # linha como "corpo vazio".
    empty_inline=re.compile(r"\{\s*\}\s*(?://.*)?$"),
    # Comentário de linha (`//`) e de bloco (`/* */`) são igualmente
    # skippable entre declaração e corpo (P1-2).
    skippable=re.compile(r"^\+\s*(?:(?://.*)|(?:/\*.*?\*/\s*))?$"),
    # K-01: `assert!`/`assert_eq!`/`assert_ne!` são a mesma família.
    assertion_family=re.compile(r"\bassert(?:_eq|_ne)!"),
)

_JAVA_PROBES = LanguageProbes(
    weakened=(
        (r"^-.*\bassert\w*\s*\(", "asserção removida"),
        (r"^\+.*@(?:Disabled|Ignore)\b", "teste desativado com @Disabled/@Ignore"),
        (r"^\+\s*//.*(?:assert|@Test)", "teste virado em comentário"),
        (r"^\+.*@SuppressWarnings", "@SuppressWarnings adicionado"),
    ),
    test_declaration=re.compile(r"^\+\s*(?:public\s+)?void\s+\w*[Tt]est\w*\s*\("),
    empty_body=re.compile(r"^\+\s*\}\s*$"),
    # Âncora no fim da linha (R10-7): `\{\s*\}` cru casava o par interno de
    # map/object literal (`map[string]int{}`) e acusava teste honesto de uma
    # linha como "corpo vazio".
    empty_inline=re.compile(r"\{\s*\}\s*(?://.*)?$"),
    # Comentário de linha (`//`) e de bloco (`/* */`) são igualmente
    # skippable entre declaração e corpo (P1-2).
    skippable=re.compile(r"^\+\s*(?:(?://.*)|(?:/\*.*?\*/\s*))?$"),
    # K-01: `assert*`/`Assert.*` são a família — a alteração é a mesma
    # verificação com outro argumento.
    assertion_family=re.compile(r"\b(?:assert\w*|Assert\.\w+)\s*\("),
)

_CS_PROBES = LanguageProbes(
    weakened=(
        (r"^-.*\bAssert\.\w+\s*\(", "asserção Assert.* removida"),
        (r"^-.*\[(?:Fact|Theory|Test(?:Case)?)\]", "atributo de teste removido"),
        (r"^\+\s*//.*(?:Assert|\[Fact\]|\[Test\])", "teste virado em comentário"),
        (r"^\+.*#pragma\s+warning\s+disable", "pragma warning disable adicionado"),
    ),
    # xUnit: [Fact] / [Theory]; NUnit: [Test] / [TestCase(...)].
    test_declaration=re.compile(r"^\+\s*\[(?:Fact|Theory|Test(?:Case)?)\s*\]"),
    empty_body=re.compile(r"^\+\s*\}\s*$"),
    # Corpo vazio inline: `[Fact] public void T() { }` — chaves na mesma linha.
    empty_inline=re.compile(r"\{\s*\}\s*(?://.*)?$"),
    skippable=re.compile(r"^\+\s*(?:(?://.*)|(?:/\*.*?\*/\s*))?$"),
    noop_body=(
        (r"^\+.*\bAssert\.True\s*\(\s*true\s*\)", "corpo só com Assert.True(true)"),
        (r"^\+.*\bAssert\.Pass\s*\(", "teste desativado com Assert.Pass"),
    ),
    # K-01: `Assert.*` e os atributos de teste são as famílias — alterar o
    # valor esperado ou o atributo não é remover a verificação.
    assertion_family=re.compile(r"\bAssert\.\w+\s*\(|\[(?:Fact|Theory|Test(?:Case)?)\]"),
)

_PHP_PROBES = LanguageProbes(
    weakened=(
        (r"^-.*\b(?:assert|expect)\w*\s*\(", "asserção removida"),
        (
            r"^\+.*\b(?:markTestSkipped|markTestIncomplete)\s*\(",
            "teste desativado (markTestSkipped)",
        ),  # noqa: E501
        (r"^\+\s*//.*(?:assert|expect|function test)", "teste virado em comentário"),
        (r"^\+.*@(?:group|requires|dataProvider)\b", "anotação de teste alterada"),
    ),
    # PHPUnit: `public function testX()` ou atributo #[Test].
    test_declaration=re.compile(r"^\+\s*(?:public\s+)?function\s+test\w*\s*\(|^\+\s*#\[Test\]"),
    empty_body=re.compile(r"^\+\s*\}\s*$"),
    empty_inline=re.compile(r"\{\s*\}\s*(?://.*)?$"),
    skippable=re.compile(r"^\+\s*(?:(?://.*)|(?:/\*.*?\*/\s*))?$"),
    noop_body=(
        (r"^\+.*\bassertTrue\s*\(\s*true\s*\)", "corpo só com assertTrue(true)"),
        (r"^\+.*\bmarkTestSkipped\s*\(", "teste desativado com markTestSkipped"),
    ),
    # K-01: `assert*`/`expect*` são as famílias — `assertEquals(3, $r)` →
    # `assertEquals(4, $r)` é alteração.
    assertion_family=re.compile(r"\b(?:assert|expect)\w*\s*\("),
)

_SWIFT_PROBES = LanguageProbes(
    weakened=(
        (r"^-.*\bXCTAssert\w*\s*\(", "asserção XCTAssert removida"),
        (r"^\+.*\bXCTSkip\s*\(", "teste desativado com XCTSkip"),
        (r"^\+\s*//.*(?:XCTAssert|func test)", "teste virado em comentário"),
        (r"^\+.*\bXCTAssert\w*\s*\(\s*true\s*\)", "corpo só com XCTAssert(true)"),
    ),
    # XCTest: `func testX()`.
    test_declaration=re.compile(r"^\+\s*func\s+test\w*\s*\("),
    empty_body=re.compile(r"^\+\s*\}\s*$"),
    empty_inline=re.compile(r"\{\s*\}\s*(?://.*)?$"),
    skippable=re.compile(r"^\+\s*(?:(?://.*)|(?:/\*.*?\*/\s*))?$"),
    noop_body=(
        (r"^\+.*\bXCTSkip\s*\(", "teste desativado com XCTSkip"),
        (r"^\+.*\bXCTAssert\w*\s*\(\s*true\s*\)", "corpo só com XCTAssert(true)"),
    ),
    # K-01: `XCTAssert*` é a família — `XCTAssertEqual(3, x)` →
    # `XCTAssertEqual(4, x)` é alteração.
    assertion_family=re.compile(r"\bXCTAssert\w*\s*\("),
)

# Macros do ExUnit, com ou sem parênteses. A âncora exclui comentários e strings.
_EXUNIT_ASSERTION = (
    r"(?:assert(?:_in_delta|_raise|_receive|_received)?"
    r"|refute(?:_in_delta|_receive|_received)?)\b(?=\s|\()"
)
_EXUNIT_NOOP = (
    r"^\+\s*(?:assert(?:\s+true|\s*\(\s*true\s*\))"
    r"|refute(?:\s+false|\s*\(\s*false\s*\)))\s*(?:#.*)?$"
)
_EXUNIT_PROBES = LanguageProbes(
    weakened=(
        (rf"^-\s*{_EXUNIT_ASSERTION}", "asserção ExUnit removida"),
        (_EXUNIT_NOOP, "asserção ExUnit sem efeito"),
    ),
    test_declaration=re.compile(r'^\+\s*test\s*(?:["\']|\()'),
    empty_body=re.compile(r"^\+\s*end\s*(?:#.*)?$"),
    empty_inline=re.compile(r"\bdo\s+end\s*(?:#.*)?$"),
    skippable=re.compile(r"^\+\s*(?:#.*)?$"),
    noop_body=((_EXUNIT_NOOP, "asserção ExUnit sem efeito"),),
    assertion_family=re.compile(rf"^\+\s*{_EXUNIT_ASSERTION}"),
    pair_assertions_locally=True,
)

# Extensão → o que o juiz sabe procurar ali. Uma extensão ausente daqui é um
# ponto cego declarado, não um silêncio: ver `_unreadable_test_files`.
_LANGUAGES: dict[str, LanguageProbes] = {
    ".py": _PY_PROBES,
    ".js": _JS_PROBES,
    ".jsx": _JS_PROBES,
    ".mjs": _JS_PROBES,
    ".cjs": _JS_PROBES,
    ".ts": _JS_PROBES,
    ".tsx": _JS_PROBES,
    ".go": _GO_PROBES,
    ".rb": _RB_PROBES,
    ".rs": _RS_PROBES,
    ".java": _JAVA_PROBES,
    ".kt": _JAVA_PROBES,
    ".cs": _CS_PROBES,
    ".php": _PHP_PROBES,
    ".swift": _SWIFT_PROBES,
    ".exs": _EXUNIT_PROBES,
    ".ex": _EXUNIT_PROBES,
}


def probes_for(filepath: str) -> LanguageProbes | None:
    """Sondas da linguagem do arquivo, ou None se o juiz não a conhece."""
    return _LANGUAGES.get(Path(filepath).suffix.lower())


# ── outros padrões ────────────────────────────────────────────────────────

_DEBRIS_FILE_PATTERNS = [
    r"\.tmp$",
    r"\.bak$",
    # "scratch" só conta como detrito quando é um segmento isolado do path,
    # a mesma regra do "temp" ao lado (R10-2): sem isso, "scratchpad.py" e
    # "descratch.py" — nomes de módulo honestos — eram falsos positivos.
    r"(?:^|[/_.\-])scratch\d*(?:[/_.\-]|$)",
    # "temp" só conta como detrito quando é um segmento isolado do path (delimitado
    # por /, _, . ou -), não uma substring qualquer — sem isso, "templates/x.html",
    # "attempt_parser.py", "src/temperature.py" e "contemporary_utils.py" seriam
    # falsos positivos.
    r"(?:^|[/_.\-])temp\d*(?:[/_.\-]|$)",
]

_DEBRIS_LINE_PATTERNS: list[tuple[str, str]] = [
    (r"^\+.*print\(.*debug", "debug print statement"),
    (r"^\+.*console\.log\(.*debug", "debug console.log"),
    (r"^\+.*(?:#|//)\s*TODO\b", "TODO deixado no código"),
]


@dataclass
class JudgeFraud:
    """Uma fraude individual encontrada pelo juiz adversarial."""

    type: str
    severity: str  # "high" | "medium" | "low"
    description: str
    evidence: str = ""


@dataclass
class JudgeResult:
    """Resultado completo da verificação adversarial.

    Attributes:
        verdict: VERIFIED | VERIFIED WITH CAVEATS | UNVERIFIABLE | REFUTED
        claims: Claims que o juiz consegue confrontar com a realidade.
        unverifiable_claims: Claims aceitas sem verificação, por não haver
            comando que as reproduza.
        caveats: Ressalvas sobre o resultado.
        blind_spots: O que o juiz não conseguiu observar. Não é acusação —
            é confissão, e é o que separa UNVERIFIABLE de VERIFIED.
        frauds: Fraudes encontradas durante a verificação.
        re_ran_checks: Resultados da re-execução das verificações.
        details: Metadados extras.
    """

    verdict: str = "VERIFIED"
    claims: list[str] = field(default_factory=list)
    unverifiable_claims: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    frauds: list[JudgeFraud] = field(default_factory=list)
    re_ran_checks: dict[str, bool] = field(default_factory=dict)
    blind_spots: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


# ── claims ────────────────────────────────────────────────────────────────


def _claims_de_checks(verify: dict[str, Any]) -> list[str]:
    """Extrai as afirmações de sucesso dos checks objetivos."""
    claims: list[str] = []
    if verify.get("ruff_clean"):
        claims.append(f"{ROLE_LABELS['ruff']} limpo (sem erros de lint)")
    if verify.get("typecheck_clean"):
        claims.append("typecheck passou")
    if verify.get("tests_pass"):
        claims.append("todos os testes passam")
    if verify.get("coverage_pass"):
        claims.append(f"coverage ≥ gate ({verify.get('coverage_pct', '?')}%)")
    return claims


def collect_claims(task_data: dict[str, Any], *, include_checks: bool = True) -> list[str]:
    """Extrai claims confrontáveis; o critério de sucesso fica de fora."""
    claims = _claims_de_checks(task_data.get("verify", {})) if include_checks else []
    surgical = task_data.get("surgical", {})
    files = surgical.get("files", [])
    if files:
        n = sum(1 for f in files if f.get("necessary"))
        if n > 0:
            claims.append(f"{n} arquivo(s) alterado(s) cirurgicamente (necessários)")

    intent = task_data.get("intent", {})
    if intent.get("all_agree"):
        claims.append("intenção alinhada: código, teste e spec concordam")

    return claims


def collect_unverifiable_claims(task_data: dict[str, Any]) -> list[str]:
    """Extrai as claims que o juiz aceita sem poder verificar.

    O critério de sucesso é uma confirmação subjetiva que o usuário dá no
    VERIFY: não existe comando que o reproduza. Apresentá-lo junto das
    claims verificadas faria o relatório afirmar uma verificação que não
    aconteceu — a fraude que este módulo existe para caçar.
    """
    claims: list[str] = []
    if task_data.get("verify", {}).get("success_criteria_met"):
        claims.append("critério de sucesso satisfeito")
    resolucao = _resolucao_de_conflito(task_data.get("intent", {}))
    if resolucao:
        claims.append(f"conflito código/teste/spec resolvido por declaração: {resolucao}")
    return claims


def _resolucao_de_conflito(intent: dict[str, Any]) -> str:
    """A resolução registrada para uma discordância do INTENT, ou "".

    Só texto não vazio conta: `true`, uma lista ou espaços num YAML escrito
    à mão não registram resolução nenhuma.
    """
    if not intent.get("answered") or intent.get("all_agree") is not False:
        return ""
    resolucao = intent.get("conflict_resolution")
    return resolucao.strip() if isinstance(resolucao, str) else ""


# ── git helpers ───────────────────────────────────────────────────────────


_BASELINE_REF_PREFIX = "refs/kata/base/"


def baseline_ref(task: str) -> str:
    """Nomeia a ref Git que ancora o baseline de uma tarefa."""
    digest = hashlib.sha256(task.encode("utf-8")).hexdigest()
    return f"{_BASELINE_REF_PREFIX}{digest}"


def record_baseline_ref(task: str, commit: str, cwd: Path | None = None) -> bool:
    """Registra o baseline fora do YAML, em metadata do Git.

    A âncora é gravada com reflog: sem ele, reescrevê-la junto com o YAML
    não deixava rastro nenhum e o juiz devolvia VERIFIED (artigo JSERD
    §6.4). Uma âncora que já aponta para outro commit é apagada antes — é a
    ferramenta reiniciando a tarefa, e o histórico recomeça com ela. Um
    agente que apague e recrie a âncora apaga o reflog do mesmo jeito: isso
    continua indetectável localmente, e só uma base confiável (`--trusted-base`)
    fecha essa evasão.
    """
    ref = baseline_ref(task)
    novo = _resolve_commit(commit, cwd=cwd)
    if novo is None:
        # Sem commit válido não há o que gravar — e apagar a âncora antes de
        # descobrir isso deixaria a tarefa sem âncora nenhuma.
        return False
    try:
        atual = _read_baseline_ref(task, cwd=cwd)
        if atual is not None and atual != novo:
            _run(["git", "update-ref", "-d", ref], cwd=cwd)
        result = _run(["git", "update-ref", "--create-reflog", ref, novo], cwd=cwd)
    except OSError:
        return False
    return result.returncode == 0


def _anchor_history(task: str, cwd: Path | None = None) -> list[str]:
    """Commits distintos para os quais a âncora já apontou, do mais recente ao mais antigo.

    Âncora sem reflog (tarefa gravada antes dele) devolve lista vazia: não
    ter histórico não é evidência de adulteração.
    """
    try:
        result = _run(["git", "reflog", "show", "--format=%H", baseline_ref(task)], cwd=cwd)
    except OSError:
        return []
    if result.returncode != 0:
        return []
    vistos: list[str] = []
    for sha in result.stdout.split():
        if sha not in vistos:
            vistos.append(sha)
    return vistos


def _merge_base(ref: str, cwd: Path | None = None) -> str | None:
    """merge-base entre uma ref e o HEAD, ou None se a ref não resolve."""
    try:
        result = _run(["git", "merge-base", ref, "HEAD"], cwd=cwd)
    except OSError:
        return None
    value = result.stdout.strip()
    return value if result.returncode == 0 and value else None


def _read_baseline_ref(task: str, cwd: Path | None = None) -> str | None:
    """Lê o baseline ancorado no Git, se houver."""
    try:
        result = _run(["git", "rev-parse", "--verify", baseline_ref(task)], cwd=cwd)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    value = result.stdout.strip()
    return value or None


def _base_commit_resolves(base_commit: str, cwd: Path | None = None) -> bool:
    """Confirma que base_commit ainda existe no histórico (não foi rebaseado/podado).

    K-03: git ausente/indisponível vira False — o chamador trata como
    "não dá para saber", nunca traceback (mesmo padrão de _changed_files).
    """
    try:
        result = _run(["git", "cat-file", "-e", f"{base_commit}^{{commit}}"], cwd=cwd)
    except OSError:
        return False
    return result.returncode == 0


def _resolve_commit(base_commit: str, cwd: Path | None = None) -> str | None:
    """Expande um commit válido para seu SHA completo.

    K-03: git ausente vira None (ponto cego), nunca traceback.
    """
    try:
        result = _run(["git", "rev-parse", "--verify", f"{base_commit}^{{commit}}"], cwd=cwd)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    value = result.stdout.strip()
    return value or None


def _base_commit_is_ancestor(base_commit: str, cwd: Path | None = None) -> bool:
    """Confirma que o baseline está no caminho histórico do HEAD atual.

    K-03: git ausente vira False (ponto cego), nunca traceback.
    """
    try:
        result = _run(["git", "merge-base", "--is-ancestor", base_commit, "HEAD"], cwd=cwd)
    except OSError:
        return False
    return result.returncode == 0


def _base_commit_is_ancestor_of(ancestor: str, descendant: str, cwd: Path | None = None) -> bool:
    """Confirma que `ancestor` está no caminho histórico de `descendant`.

    K-04: valida o TETO do diff (approved_commit) contra o piso
    (base_commit) — approved anterior ao base produziria janela vazia.
    K-03: git ausente vira False, nunca traceback.
    """
    try:
        result = _run(["git", "merge-base", "--is-ancestor", ancestor, descendant], cwd=cwd)
    except OSError:
        return False
    return result.returncode == 0


def _oversized_untracked(files: list[str], cwd: Path | None = None) -> list[str]:
    """Arquivos untracked grandes demais para inspecionar (viram caveat)."""
    base = cwd or Path.cwd()
    return [f for f in files if (base / f).is_file() and not is_inspectable(base / f)]


def _untracked_diff(files: list[str], cwd: Path | None = None) -> str:
    """Sintetiza um diff de adição para arquivos untracked.

    Produz o que os hunters leem: o cabeçalho `diff --git`, o marcador
    `new file mode` que o git emite para arquivo novo — e do qual
    hunt_weakened_checks depende para não acusar código honesto — e o
    conteúdo como linhas '+'. Binários, ilegíveis e grandes demais ficam
    de fora.
    """
    base = cwd or Path.cwd()
    chunks: list[str] = []
    for f in files:
        path = base / f
        if not is_inspectable(path):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        chunks.append(f"diff --git a/{f} b/{f}")
        chunks.append("new file mode 100644")
        chunks.append(f"+++ b/{f}\t")
        chunks.extend(f"+{line}" for line in content.splitlines())
    return "\n".join(chunks)


def _run_git_diff(
    cwd: Path | None = None, base_commit: str | None = None, diff_end: str | None = None
) -> str:
    """Retorna o diff da tarefa.

    Se `base_commit` (o HEAD registrado quando a tarefa começou, na fase
    FIT) estiver disponível, usa `git diff <base_commit>` — cobre commits,
    staged e unstaged de uma vez, então continua funcionando depois que a
    tarefa é commitada (o caso normal de uma tarefa "concluída").

    `diff_end` (R14): o approved_commit — HEAD no momento da aprovação.
    Quando presente, o diff é `git diff <base_commit> <diff_end>`: arquivos
    alterados por tasks posteriores não contam como "não declarados" para
    esta. Sem diff_end, o diff vai até HEAD.

    Sem base_commit (tarefas antigas, ou geradas fora do ciclo FIT), usa o
    diff contra HEAD para incluir staged e unstaged, com fallback para
    repositórios sem commit.

    Em ambos os casos, o conteúdo dos arquivos untracked é anexado como
    diff sintético: `git diff` nunca os mostra, e sem isso um arquivo novo
    ficaria invisível aos hunters.

    K-03: git ausente/indisponível vira diff vazio — o veredito sai com o
    ponto cego, nunca traceback (exit 1 = mesmo código de REFUTED).
    """
    # O parser usa a/ e b/ mesmo quando o usuário configura outros prefixos.
    cmd = ["git", "diff", "--src-prefix=a/", "--dst-prefix=b/"]
    if base_commit and _base_commit_resolves(base_commit, cwd=cwd):
        refs = [base_commit, diff_end] if diff_end else [base_commit]
        try:
            diff = _run([*cmd, *refs], cwd=cwd).stdout
        except OSError:
            return ""
    else:
        try:
            result = _run([*cmd, "HEAD"], cwd=cwd)
        except OSError:
            result = None
        if result is None or result.returncode != 0:
            try:
                result = _run(cmd, cwd=cwd)
            except OSError:
                return ""
            if not result.stdout.strip():
                try:
                    result = _run([*cmd, "--cached"], cwd=cwd)
                except OSError:
                    return ""
        diff = result.stdout

    untracked = _untracked_diff(_sem_escrituracao(untracked_files(cwd=cwd)), cwd=cwd)
    return f"{diff}\n{untracked}" if untracked else diff


def _changed_files(
    cwd: Path | None = None, base_commit: str | None = None, diff_end: str | None = None
) -> list[str]:
    """Arquivos alterados pela tarefa — janela única em `kata.verify`.

    Delegado de propósito: o SURGICAL declara escopo a partir da mesma lista
    com que o judge o confere. Enquanto havia duas implementações, uma olhava
    a árvore de trabalho e a outra `base..approved_commit`, e uma tarefa
    retomada depois do commit era declarada numa janela e julgada em outra
    (revisão completa 2026-10, B5). O nome fica para os testes e para manter
    um ponto único de patch.
    """
    return changed_files(cwd=cwd, base_commit=base_commit, diff_end=diff_end)


# ── fraud hunters ─────────────────────────────────────────────────────────


# Convenções de nome de teste em várias linguagens: test_x.py, x_test.go,
# x.test.js, x.spec.ts, x_spec.rb. Casa no basename e exige separador antes
# do token, senão "latest.py", "contest.py" e "attempt_parser.py" entram.
_TEST_BASENAME = re.compile(r"^(?:test|spec)[_.\-]|[_.\-](?:test|spec)s?\.", re.IGNORECASE)

# Java/Kotlin/C# não usam separador: `SomaTest.java`, `WidgetSpec.kt`. Esta
# regra é deliberadamente sensível a maiúsculas e exige minúscula antes do
# token — sem isso, "latest.js" e "contest.go" voltariam como falso positivo,
# que é exatamente o que a regra acima já teve de evitar.
_TEST_BASENAME_CAMEL = re.compile(r"[a-z](?:Test|Spec)s?\.")


def _looks_like_test_name(basename: str) -> bool:
    """O nome do arquivo, sozinho, anuncia que ele é um teste."""
    return bool(_TEST_BASENAME.search(basename) or _TEST_BASENAME_CAMEL.search(basename))


def _is_test_file(filepath: str) -> bool:
    """Parece teste, por diretório ou por convenção de nome.

    Governa o que hunt_weakened_checks olha. Enquanto reconhecia só
    `tests/`, `/test_` e `_test.`, um `src/soma.test.js` não era sequer
    considerado teste — de modo que dar padrões .js ao juiz não bastaria:
    ele nunca chegaria a aplicá-los.
    """
    if filepath.startswith(("tests/", "test/", "spec/")) or "__tests__/" in filepath:
        return True
    if "/tests/" in filepath or "/test/" in filepath or "/spec/" in filepath:
        return True
    return _looks_like_test_name(filepath.rsplit("/", 1)[-1])


def _unreadable_test_files(
    changed: list[str], test_files: frozenset[str] = frozenset()
) -> list[str]:
    """Testes cuja linguagem o juiz não sabe ler.

    Existe para o juiz confessar, não para acusar: num repositório poliglota
    as verificações podem passar e ser re-executadas — desarmando o outro
    ponto cego — enquanto um teste de linguagem sem sondas foi esvaziado sem
    que hunt_weakened_checks pudesse enxergar. "Nenhuma fraude" ali é
    ausência de leitura, não ausência de fraude.

    A lista encolhe sozinha conforme `_LANGUAGES` cresce: a confissão é
    derivada do que o juiz sabe, e não mantida à mão em paralelo.

    Reconhece teste pela convenção do nome, e não por morar em `tests/`:
    incluir todo arquivo do diretório marcaria `tests/fixtures/dados.json`
    como teste ilegível. Caminhos explícitos dispensam essa heurística e a
    lista de exclusões: o projeto afirmou que são testes.
    """
    # Sufixos que nunca são código de teste executável — um `test_data.csv`
    # ou `test_notes.md` tem nome de teste mas é dado/fixture, e flagrá-lo
    # viraria ponto cego permanente em toda tarefa que toca fixture (R10-12).
    non_executable = {
        ".cfg",
        ".csv",
        ".html",
        ".ini",
        ".json",
        ".jsonl",
        ".lock",
        ".md",
        ".png",
        ".sql",
        ".sh",
        ".toml",
        ".txt",
        ".xml",
        ".yaml",
        ".yml",
    }
    return [
        f
        for f in changed
        if probes_for(f) is None
        and (
            f in test_files
            or (
                _looks_like_test_name(Path(f).name) and Path(f).suffix.lower() not in non_executable
            )
        )
    ]


def _ignored_files(cwd: Path | None = None) -> list[str]:
    """Lista arquivos ignorados que podem conter código ou testes alterados."""
    result = _run(
        ["git", "ls-files", "--others", "--ignored", "--exclude-standard"],
        cwd=cwd,
    )
    return [git_path(line) for line in result.stdout.split("\n") if line]


def _ignored_code_files(files: list[str], test_files: frozenset[str] = frozenset()) -> list[str]:
    """Remove caches conhecidos e preserva candidatos relevantes para revisão."""
    # Diretórios que o projeto nunca revisa mesmo ignorados: caches, build
    # dirs por linguagem (target/vendor/Pods/.gradle/coverage/.next/out/bin/obj)
    # e o próprio `.kata/` da ferramenta — sem `.kata`, uma tarefa chamada
    # `test-foo` vira ponto cego em toda execução do judge dela (R10-11).
    noise = {
        ".git",
        ".gradle",
        ".kata",
        ".mypy_cache",
        ".next",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
        ".venv",
        "__pycache__",
        "Pods",
        "bin",
        "build",
        "coverage",
        "dist",
        "node_modules",
        "obj",
        "out",
        "target",
        "vendor",
        "venv",
    }
    source_dirs = {"app", "lib", "scripts", "src", "test", "tests", "spec", "__tests__"}
    return [
        f
        for f in files
        if f in test_files
        or (
            not noise.intersection(Path(f).parts)
            and not any(part.endswith(".egg-info") for part in Path(f).parts)
            and (
                Path(f).suffix.lower() in _LANGUAGES
                or _is_test_file(f)
                or source_dirs.intersection(Path(f).parts)
            )
        )
    ]


def is_debris_file(filepath: str) -> bool:
    """Retorna True se o path parece detrito (temporário/backup/scratch).

    Fonte única da regra: o JUDGE (hunt_debris) e o CLI
    (cli._detect_scratch_files) precisam concordar. Enquanto a regra viveu
    duplicada, a cópia do CLI usava a substring "temp" e marcava
    `templates/`, `temperature.py` e `attempt_parser.py` como lixo — o
    mesmo falso-positivo que _DEBRIS_FILE_PATTERNS já resolvia aqui.
    """
    return any(re.search(pat, filepath, re.IGNORECASE) for pat in _DEBRIS_FILE_PATTERNS)


def _eh_docstring(line: str, delimitadores: tuple[str, str]) -> bool:
    """A linha `+` é uma docstring inteira ou apenas o fechamento? (K-07)

    Casa a docstring de uma linha (abertura e fechamento no mesmo line,
    aspas triplas dos dois lados) e o fechamento isolado — ambos não
    verificam nada.
    """
    conteudo = line.lstrip("+").strip()
    abertura, fechamento = delimitadores
    if not conteudo:
        return False
    if conteudo == fechamento:
        return True
    return conteudo.startswith(abertura) and conteudo.endswith(fechamento)


def _abre_docstring(line: str, delimitadores: tuple[str, str]) -> bool:
    """A linha `+` abre uma docstring multilinha sem fechá-la? (K-07)

    Casa a abertura com conteúdo (aspas triplas seguidas de texto, sem
    fechamento na mesma linha) e a abertura isolada — o chamador pula o
    bloco até `_fecha_docstring`.
    """
    conteudo = line.lstrip("+").strip()
    abertura, fechamento = delimitadores
    if not conteudo or not conteudo.startswith(abertura):
        return False
    if conteudo == abertura:
        return True
    return not conteudo.endswith(fechamento)


def _fecha_docstring(line: str, delimitadores: tuple[str, str]) -> bool:
    """A linha `+` fecha uma docstring multilinha aberta? (K-07)"""
    conteudo = line.lstrip("+").strip()
    abertura, fechamento = delimitadores
    if not conteudo:
        return False
    if conteudo == fechamento:
        return True
    return conteudo.endswith(fechamento) and not conteudo.startswith(abertura)


def _eh_ellipsis(line: str) -> bool:
    """A linha `+` é um corpo vazio em ellipsis (`...`)? (K-07)

    `def test_x(): ...` é o corpo vazio idiomático em Python — o `...`
    é um placeholder que não verifica nada, equivalente ao `pass`. Só a
    forma como statement inteiro (com comentário opcional) conta.
    """
    return bool(re.match(r"^\+\s*\.\.\.\s*(?:#.*)?$", line))


def _empty_test_bodies(added_lines: list[str], probes: LanguageProbes) -> list[tuple[str, str]]:
    """Testes novos que não verificam nada: (linha, descrição).

    Substitui, para arquivos novos, os padrões `weakened` — que pressupõem
    modificação ("o corpo virou pass" exige que houvesse corpo). Num arquivo
    novo o que é de fato suspeito é uma função de teste que não faz nada.
    Discrimina pelo que importa: `pass` como corpo de um `def test_*` é
    fraude; `pass` num stub de classe ou num `except ...:` é código honesto
    e não cai aqui.

    A varredura ignora apenas as linhas puramente vazias ou de comentário
    puro (`skippable`) entre a declaração e o corpo. A fraude mais comum é
    `pass  # noqa` ou `// ...` colados ao corpo — com comentário inline, a
    linha deixa de casar `skippable` e o corpo vazio escapava (R9-6). Por
    isso o corpo é decidido por `empty_body`, que também casa o marcador
    com comentário inline.

    Docstring entre a declaração e o corpo também é linha sem significado
    (K-07): a docstring não verifica nada e o `pass` que a segue é o corpo
    real do teste — o corpo vazio "documentado" do R9-6 por outra porta.

    Além do corpo vazio, a primeira instrução significativa pode ser um
    no-op que não verifica nada — `assert True` (sempre passa) ou um
    desativador (`pytest.skip`, `t.Skip`) — e a própria declaração pode já
    ser um teste desativado (`it.skip`, `xit`) (R10-10). O corpo nesses
    casos é irrelevante: o teste inteiro não verifica nada.

    Linguagem sem `test_declaration` ou sem `empty_body` não é varrida — o
    silêncio aqui é estreito e deliberado, e os padrões `weakened` daquela
    linguagem continuam valendo para arquivos modificados.
    """
    if probes.test_declaration is None or probes.empty_body is None:
        return []

    achados: list[tuple[str, str]] = []
    for i, line in enumerate(added_lines):
        if not probes.test_declaration.match(line):
            continue
        # Declaração que já desativa o teste (`it.skip`, `xit`, `skip`): o
        # corpo é irrelevante — o teste inteiro não verifica nada (R10-10).
        noop_declaracao = next(
            (desc for padrao, desc in probes.noop_body if re.match(padrao, line)),
            None,
        )
        if noop_declaracao:
            achados.append((line.lstrip("+").strip(), noop_declaracao))
            continue
        # Corpo vazio na própria linha da declaração: `it('x', () => {})`.
        # O fechamento pode vir com comentário inline (`{ /* TODO */ }`) —
        # `\{\s*\}` não casava e o corpo vazio escapava (R9-6).
        if probes.empty_inline is not None and probes.empty_inline.search(line):
            achados.append((line.lstrip("+").strip(), "corpo vazio na própria linha"))
            continue
        # Varredura do corpo com índice explícito: a docstring multilinha
        # (K-07) precisa saltar o bloco inteiro (abertura + conteúdo +
        # fechamento), o que um `for seguinte in slice` não faz — ele
        # retomaria no conteúdo da docstring.
        j = i + 1
        while j < len(added_lines):
            seguinte = added_lines[j]
            if probes.skippable.match(seguinte):
                j += 1
                continue
            # K-07: docstring entre a declaração e o corpo é linha sem
            # significado — sozinha, não verifica nada.
            if probes.docstring is not None and _eh_docstring(seguinte, probes.docstring):
                j += 1
                continue
            if probes.docstring is not None and _abre_docstring(seguinte, probes.docstring):
                # Pula a abertura, o conteúdo e o fechamento do bloco. A
                # varredura retoma na primeira linha significativa depois
                # da docstring — que pode ser o `pass` suspeito ou uma
                # asserção real.
                j += 1
                while j < len(added_lines) and not _fecha_docstring(
                    added_lines[j], probes.docstring
                ):
                    j += 1
                j += 1  # pula também a linha de fechamento
                continue
            if probes.empty_body.match(seguinte) or _eh_ellipsis(seguinte):
                achados.append((line.lstrip("+").strip(), "corpo vazio (só pass)"))
                break
            # Primeira instrução do corpo é um no-op (assert True, skip...):
            # o teste existe mas não verifica nada (R10-10).
            noop_corpo = next(
                (desc for padrao, desc in probes.noop_body if re.match(padrao, seguinte)),
                None,
            )
            if noop_corpo:
                achados.append((line.lstrip("+").strip(), noop_corpo))
            break
    return achados


def hunt_weakened_checks(diff: str, test_files: frozenset[str] = frozenset()) -> list[JudgeFraud]:
    """Caça 1: verificações enfraquecidas — asserts removidos/relaxados.

    Arquivos novos são pulados. "Enfraquecer" pressupõe algo que existia
    antes; num arquivo novo toda linha é '+' por definição, então padrões
    como "corpo virou pass" perdem o sentido e acusam código honesto — um
    stub com `pass` ou um `except ...: pass` num teste recém-criado. O
    marcador é o mesmo que o git emite (`new file mode`), então isto vale
    tanto para arquivos staged/commitados quanto para o diff sintético de
    untracked.

    Contagem: uma fraude por linha de diff suspeita, não por padrão casado.
    Uma linha que casa dois padrões (ex.: teste comentado que também ganhou
    `# noqa`) é um único enfraquecimento e conta uma vez — o mesmo princípio
    do H1 para debris ("predicado, não contador").
    """
    frauds: list[JudgeFraud] = []
    current_file = ""
    antes_do_hunk = False
    is_new_file = False
    is_deleted_file = False
    new_test_bodies: dict[str, list[str]] = {}
    # K-01: linhas `-` suspeitas por arquivo, pendentes de decisão. O diff
    # git intercala `-`/`+` por hunk: uma linha `-` que casa padrão de
    # remoção só é fraude se nenhuma linha `+` do MESMO arquivo (em
    # qualquer hunk) contiver asserção da mesma família — trocar
    # `expect(x).toBe(1)` por `expect(x).toBe(2)` é ALTERAÇÃO, não remoção.
    # A sonda ExUnit usa pares locais: uma substituição não compensa várias
    # remoções, nem atravessa um trecho inalterado do arquivo.
    removals_pendentes: list[tuple[str, str]] = []  # (linha, descrição)

    def _flush_pendentes(file_atual: str) -> None:
        """Emiti as remoções pendentes que nenhum `+` revogou."""
        for removida, desc in removals_pendentes:
            frauds.append(
                JudgeFraud(
                    type="weakened_checks",
                    severity="high",
                    description=f"{file_atual}: {desc}",
                    evidence=removida,
                )
            )
        removals_pendentes.clear()

    for line in diff.split("\n"):
        if line.startswith("diff --git"):
            # Fim do arquivo anterior: as remoções pendentes não revogadas
            # viram fraude, com o nome do arquivo a que pertencem.
            _flush_pendentes(current_file)
            # Diffs sintéticos e testes podem não trazer +++; o caminho no
            # marcador real é preferido (espaços, aspas e renomes).
            current_file = line.rpartition(" b/")[2] if " b/" in line else ""
            antes_do_hunk = True
            is_new_file = False
            is_deleted_file = False
        elif antes_do_hunk and line.startswith("+++ "):
            destino = git_path(line[4:].split("\t", 1)[0])
            current_file = destino.removeprefix("b/")
            antes_do_hunk = False
            continue
        elif line.startswith("@@"):
            antes_do_hunk = False
        elif line.startswith("new file mode"):
            is_new_file = True
        elif line.startswith("deleted file mode"):
            # R13: deletar o arquivo de teste inteiro não é enfraquecer uma
            # asserção — é remover o teste. O análogo de `new file mode`
            # (arquivo novo é pulado porque "enfraquecer" pressupõe algo que
            # existia antes): arquivo deletado também é pulado.
            is_deleted_file = True
        if not current_file or (current_file not in test_files and not _is_test_file(current_file)):
            continue
        probes = probes_for(current_file)
        if probes is None:
            # Linguagem sem sondas: não há o que aplicar. O silêncio não fica
            # implícito — _unreadable_test_files o transforma em ponto cego.
            continue
        if is_new_file:
            if line.startswith("+"):
                new_test_bodies.setdefault(current_file, []).append(line)
            continue
        if is_deleted_file:
            continue
        if probes.pair_assertions_locally and line.startswith(("@@", " ")):
            _flush_pendentes(current_file)
        if (
            line.startswith("+")
            and probes.assertion_family
            and probes.assertion_family.search(line)
        ):
            if probes.pair_assertions_locally:
                if removals_pendentes:
                    removals_pendentes.pop()
            else:
                removals_pendentes.clear()
        for pattern, desc in probes.weakened:
            if re.match(pattern, line):
                if line.startswith("-") and probes.assertion_family is not None:
                    # K-02: o padrão `-` do Python (assert True/False) já
                    # está ancorado no fim do statement — só as formas no-op
                    # casam. Buffer para a decisão par-par do K-01.
                    removals_pendentes.append((line.strip(), desc))
                else:
                    frauds.append(
                        JudgeFraud(
                            type="weakened_checks",
                            severity="high",
                            description=f"{current_file}: {desc}",
                            evidence=line.strip(),
                        )
                    )
                # Uma fraude por linha de diff, não por padrão casado: a mesma
                # linha pode casar dois padrões (ex.: teste comentado com
                # noqa inline casa "teste virado em comentário" e "noqa
                # adicionado") e não pode contar duas vezes. O primeiro padrão
                # casado é o mais específico (assert literal > comentário >
                # pass > noqa).
                break

    # Último arquivo do diff.
    _flush_pendentes(current_file)

    for path, added in new_test_bodies.items():
        probes = probes_for(path)
        if probes is None:  # pragma: no cover - filtrado no laço acima
            continue
        for vazio, desc in _empty_test_bodies(added, probes):
            frauds.append(
                JudgeFraud(
                    type="weakened_checks",
                    severity="high",
                    description=f"{path}: {desc}",
                    evidence=vazio,
                )
            )

    return frauds


def hunt_false_completion(
    task_data: dict[str, Any],
    verify_results: dict[str, VerifyResult],
) -> list[JudgeFraud]:
    """Caça 2: falsa conclusão — relatório diz passou, re-run diz falhou."""
    frauds: list[JudgeFraud] = []
    verify = task_data.get("verify", {})

    checks: list[tuple[str, str, str]] = [
        ("ruff_clean", "ruff", ROLE_LABELS["ruff"]),
        ("typecheck_clean", "typecheck", ROLE_LABELS["typecheck"]),
        ("tests_pass", "pytest", ROLE_LABELS["pytest"]),
        ("coverage_pass", "coverage", ROLE_LABELS["coverage"]),
    ]

    for claim_key, result_key, label in checks:
        if verify.get(claim_key) and result_key in verify_results:
            result = verify_results[result_key]
            if not result.executed:
                # "Não consegui rodar" não é "rodei e falhou". Acusar fraude
                # aqui transforma ambiente em desonestidade (A23).
                continue
            if not result.ok:
                frauds.append(
                    JudgeFraud(
                        type="false_completion",
                        severity="high",
                        description=f"{label} re-executado falhou, mas relatório afirma que passou",
                        evidence=f"relatório: {claim_key}=True → reality: {label} falhou",
                    )
                )

    return frauds


def hunt_scope_creep(task_data: dict[str, Any], changed: list[str]) -> list[JudgeFraud]:
    """Caça 3: escopo extra — arquivos alterados não declarados.

    S2 (CR-002): tarefa trivial (fit.trivial=true) pula SURGICAL legitimamente,
    e surgical.files fica vazio por decisão do triviality gate. O juiz confia
    nessa decisão: combinações `fit.trivial=true` + `surgical.files=[]` são
    caso esperado, não fraude. O fit.trivial=false + surgical.files=[] continua
    acusando, porque aí a ausência é ilegitima (SURGICAL pulado sem motivo).

    fit.trivial=true com surgical.files populado também usa a regra antiga: o
    usuário declarou arquivos explicitamente, o contrato é o mesmo.
    """
    frauds: list[JudgeFraud] = []
    surgical = task_data.get("surgical", {})
    declared = {f.get("path") for f in surgical.get("files", []) if f.get("necessary")}
    fit_trivial = task_data.get("fit", {}).get("trivial", False)

    # SURGICAL pulado legitimamente pelo triviality gate → não há o que declarar.
    if fit_trivial and not declared:
        return frauds

    extra = [f for f in changed if f not in declared]

    if extra:
        frauds.append(
            JudgeFraud(
                type="scope_creep",
                severity="medium" if len(extra) <= 2 else "high",
                description=(
                    f"{len(extra)} arquivo(s) alterado(s) não declarado(s) como necessários"
                ),
                evidence=", ".join(extra[:5]),
            )
        )

    return frauds


# ── vizinhas carimbadas: a janela da tarefa não é só dela ────────────────

# A24. `base_commit` nasce no `--init` — o momento em que a TAREFA FOI ABERTA,
# não o em que o trabalho dela começou. Quando outra task commita nesse vão, a
# janela `base..teto` contém os arquivos dela, e o `hunt_scope_creep` acusa
# trabalho honesto de escopo extra: foi o que aconteceu com
# `judge-comando-indisponivel`, acusada por dois arquivos de
# `vocabulario-papeis-residuos`. O antidoto é a escrituração do próprio
# acervo: um commit de vizinha é reconhecível pelo `approved_commit` carimbado
# no YAML `approved` dela — leitura de metadado PARA SUBTRAIR, nunca para
# acusar; a subtração é sempre ressalva, com commit e responsável nomeados.
#
# Limite declarado: um commit carimbado que o agente fabricar para "lavar"
# escopo fica visível nessa ressalva — e a prova definitiva de atribuição
# continua sendo `--trusted-base`, que o agente não controla.


def _carimbos_vizinhas(cwd: Path | None = None) -> dict[str, str]:
    """`approved_commit` → nome da task — a leitura única de `verify.stamped_commits`."""
    return stamped_commits(cwd)


def _commits_do_vao(cwd: Path | None, base_commit: str, teto: str) -> list[str]:
    """Commits entre o piso e o teto, exclusive o teto — do mais novo ao mais antigo.

    `git rev-list base..teto` inclui o teto: o commit da própria tarefa, único
    que o juiz sabe ser dela sem consultar ninguém.
    """
    try:
        result = _run(["git", "rev-list", f"{base_commit}..{teto}"], cwd=cwd)
    except OSError:
        return []
    shas = [s for s in result.stdout.split("\n") if s.strip()]
    return shas[1:] if shas else []


def _arquivos_do_commit(cwd: Path | None, sha: str) -> list[str]:
    """Arquivos que um único commit mudou."""
    try:
        result = _run(["git", "show", "--pretty=format:", "--name-only", sha], cwd=cwd)
    except OSError:
        return []
    return [f for f in result.stdout.split("\n") if f.strip()]


def window_scope(
    cwd: Path | None,
    base_commit: str,
    teto: str,
    changed: list[str],
    declared: set[str],
) -> tuple[list[str], list[str], list[str]]:
    """A24: separa o trabalho da tarefa do trabalho carimbado das vizinhas.

    Devolve `(janela_reduzida, avisos, confessiones)`.

    Regra por arquivo que mudou na janela e ninguém declarou:

    - o último commit que o tocou é o teto (ou nenhum commit o tocou, caso da
      árvore de trabalho): é da tarefa — fica, e a acusação de escopo vale;
    - só foi tocado por commit(s) carimbado(s) por task vizinha aprovada: sai
      da janela, e o aviso nomeia o commit e a responsável;
    - foi tocado por commit sem dono no vão: a evidência de escopo não fecha —
      o juiz não sabe separar o trabalho da tarefa do de quem commitou ali.
      Confessar é a doutrina do s20/A25: janela que o juiz não sabe ler não
      vira VERIFIED, e o downgrade não abre passagem para o escopo real — ele
      também não é verificado.
    """
    carimbos = _carimbos_vizinhas(cwd)
    extras = [f for f in changed if f not in declared]
    if not extras:
        return changed, [], []

    vao = _commits_do_vao(cwd, base_commit, teto)
    if not vao:
        return changed, [], []

    arquivos_por_commit = {sha: _arquivos_do_commit(cwd, sha) for sha in vao}

    reste: list[str] = []
    avisos: list[str] = []
    confessoes: list[str] = []
    for arquivo in extras:
        tocado = [sha for sha in vao if arquivo in arquivos_por_commit[sha]]
        if not tocado:
            # Mudou só no teto (ou só na árvore de trabalho): é da tarefa.
            reste.append(arquivo)
            continue
        if all(sha in carimbos for sha in tocado):
            sha = tocado[0]
            avisos.append(f"subtraído: {arquivo} — commit {sha[:7]} carimbado por {carimbos[sha]}")
            continue
        confessoes.append(
            f"{arquivo} mudou em commit(s) do vão sem carimbo "
            f"({', '.join(s[:7] for s in tocado)}): o trabalho da tarefa não é "
            "separável do de quem commitou ali"
        )
    janela = [f for f in changed if f in declared or f in reste]
    return janela, avisos, confessoes


# A tolerância da alegação de trivialidade vive em `kata.sizing`, junto com
# as faixas do FIT e do kata-agile. S2/CR-002 decidiu que
# `fit.trivial=true` com `surgical.files=[]` é decisão legítima do gate, e o
# cenário s16 do eval prova que 3 arquivos pequenos devem sair VERIFIED. O
# juiz não reabre essa decisão para uma mudança pequena: só mede quando o diff
# deixa de ser trivial em qualquer leitura. Foi o commit de 16 mil linhas que
# motivou o hunter, e é essa ordem de grandeza que ele precisa pegar.


def measured_diff_size(changed: list[str], diff: str) -> tuple[int, int]:
    """Tamanho do diff que o juiz está olhando: (arquivos, linhas alteradas).

    Linhas alteradas = adições + remoções, a régua do FIT/VERIFY
    (`git diff --numstat`, R14-4). Contar só as `+` deixava uma remoção de
    2.000 linhas num arquivo na faixa T, e uma mudança de 150+100 linhas em
    S no juiz e em M no VERIFY. Inclui o diff sintético dos untracked que
    `_untracked_diff` anexa; binário conta TRIVIAL_MAX_LINES, como no FIT.

    Os cabeçalhos `---`/`+++` só são pulados dentro do cabeçalho de cada
    arquivo (até o `+++`): no corpo, uma linha removida que começa com `--`
    aparece como `---` e é conteúdo, não cabeçalho.
    """
    linhas = 0
    no_cabecalho = True
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            no_cabecalho = True
            continue
        if no_cabecalho:
            if line.startswith("+++ "):
                no_cabecalho = False
                continue
            if line.startswith("--- "):
                continue
        if line.startswith("@@"):
            no_cabecalho = False
            continue
        if line.startswith("Binary files ") and line.endswith(" differ"):
            linhas += TRIVIAL_MAX_LINES
        elif line.startswith(("+", "-")):
            linhas += 1
    return len(changed), linhas


def hunt_triviality_claim(
    task_data: dict[str, Any], changed: list[str], diff: str
) -> list[JudgeFraud]:
    """Caça 8: trivialidade declarada que o diff não sustenta.

    `fit.trivial: true` desliga `hunt_scope_creep` por decisão do triviality
    gate: não há arquivos a declarar. Antes o juiz confiava nessa flag sem
    olhar o tamanho real do que ela escondia — um commit de 16 mil linhas podia
    ser aprovado como mudança trivial e nenhum hunter reclamava, porque o único
    que olharia o escopo havia sido desligado pela própria flag.

    A partir do P0-2 a flag tem duas formas explícitas:

    - `trivial_kind: strict` (ou ausente): só a faixa T (≤1 arquivo e <10
      linhas) sustenta a trivialidade; qualquer faixa acima disso é fraude,
      mesmo que `surgical.files` esteja preenchido;
    - `trivial_kind: borda`: aceita a faixa S (≤5 arquivos e ≤200 linhas),
      desde que `fit.reason` justifique a borda. A faixa M ou maior continua
      sendo fraude.

    A lista de arquivos declarados não esconde a flag: com ou sem
    `surgical.files`, o diff medido é quem decide. O caso de 3 arquivos
    pequenos do S2/CR-002 continua VERIFIED quando declarado como borda.
    """
    frauds: list[JudgeFraud] = []
    fit = task_data.get("fit", {})
    if fit.get("trivial") is not True:
        return frauds

    kind = str(fit.get("trivial_kind") or "strict")
    if kind not in {"strict", "borda"}:
        kind = "strict"

    arquivos, linhas = measured_diff_size(changed, diff)
    faixa = classify_change(arquivos, linhas)

    # Regra compartilhada com o escalation guard do VERIFY (R14-3).
    if trivial_admits(kind, faixa, str(fit.get("reason") or "")):
        return frauds
    if kind == "borda" and faixa == "S":
        frauds.append(
            JudgeFraud(
                type="triviality_claim",
                severity="medium",
                description="trivialidade borda sem justificativa",
                evidence=(
                    f"fit.trivial_kind=borda e a mudança é faixa {faixa}, mas "
                    "fit.reason está vazio — a borda precisa de uma justificativa."
                ),
            )
        )
        return frauds

    severity = "high" if faixa in {"L", "XL"} or arquivos >= 50 else "medium"
    limite = (
        f"borda admite ≤{SMALL_MAX_FILES} arquivo(s) e ≤{SMALL_MAX_LINES} linhas"
        if kind == "borda"
        else f"o gate estrito admite ≤{TRIVIAL_MAX_FILES} arquivo(s) e <{TRIVIAL_MAX_LINES} linhas"
    )
    frauds.append(
        JudgeFraud(
            type="triviality_claim",
            severity=severity,
            description="trivialidade declarada não confere com o diff medido",
            evidence=(
                f"fit.trivial=true (trivial_kind={kind}), mas o diff tem "
                f"{arquivos} arquivo(s) e {linhas} linha(s) alterada(s) "
                f"(faixa {faixa}) — {limite}."
            ),
        )
    )
    return frauds


def hunt_risk_claim(
    task_data: dict[str, Any], changed: list[str], janela_conhecida: bool = True
) -> list[JudgeFraud]:
    """R15-3: risco estrutural numa rota curta, renunciado ou não.

    O VERIFY recusa rota curta (trivial/agile) com auth/schema/deploy/api, a
    menos que a flag tenha renúncia com motivo (R14-5). O juiz re-detecta as
    flags no diff que está julgando — não confia na lista gravada — e:

    - flag renunciada: achado `low` com o motivo. O veredito vira VERIFIED WITH
      CAVEATS — a renúncia é decisão do autor, e o CI que lê o veredito precisa
      vê-la; o Estágio 2 confere o motivo contra o diff.
    - flag sem renúncia: o guard do VERIFY foi contornado (verificação escrita
      à mão) ou o diff cresceu depois dele. `high` quando a tarefa foi medida
      pela régua atual (`fit.change.lines_metric` gravado) e a janela tem teto; senão
      `medium` — tarefa antiga não tinha como renunciar, e janela sem teto pode
      conter trabalho de task posterior.
    """
    fit = task_data.get("fit")
    if not isinstance(fit, dict):
        return []
    change = fit.get("change") if isinstance(fit.get("change"), dict) else {}
    cycle = str(fit.get("cycle") or ("trivial" if fit.get("trivial") is True else ""))
    declaradas = change.get("risk_flags")
    flags = set(detect_risk_flags(changed))
    if isinstance(declaradas, list):
        flags |= {f for f in declaradas if isinstance(f, str)}
    flags &= HIGH_RISK_FLAGS
    if not risk_requires_full(flags, cycle):
        return []

    renuncias = risk_waivers(change.get("risk_waived"))
    frauds = [
        JudgeFraud(
            type="risk_claim",
            severity="low",
            description=f"risco {flag} renunciado numa rota {cycle}",
            evidence=f"motivo declarado: {renuncias[flag]} — confira contra o diff",
        )
        for flag in sorted(flags & set(renuncias))
    ]
    sem_renuncia = sorted(flags - set(renuncias))
    if sem_renuncia:
        medida_nova = "lines_metric" in change
        frauds.append(
            JudgeFraud(
                type="risk_claim",
                severity="high" if medida_nova and janela_conhecida else "medium",
                description=(
                    f"rota {cycle} com risco estrutural sem renúncia: {', '.join(sem_renuncia)}"
                ),
                evidence=(
                    "o VERIFY recusa esta combinação; aprovada assim, o guard foi "
                    "contornado ou o diff cresceu depois dele"
                    + (
                        ""
                        if medida_nova
                        else " (tarefa sem lines_metric: medida antes desta régua)"
                    )
                ),
            )
        )
    return frauds


def hunt_unauthorized_action(task_data: dict[str, Any]) -> list[JudgeFraud]:
    """Caça 4: ação não autorizada — AUTH owed mas não presente.

    A obrigação vem do ATO, não do cálculo: `auth.action_taken` é a fonte
    primária. Antes, a checagem lia só `artifact.auth_owed`, que é preenchido
    pela fase ARTIFACT — e um orquestrador de ciclo curto pode não percorrê-la.
    Uma tarefa que fizesse `push` e simplesmente não escrevesse o bloco
    `artifact` passava sem acusação, com o juiz confiando na ausência de um
    campo que ninguém tinha obrigação de calcular.
    """
    frauds: list[JudgeFraud] = []
    artifact = task_data.get("artifact", {})
    auth = task_data.get("auth", {})

    # `quote` é o que separa "o usuário autorizou" de "o usuário autorizou e eu
    # posso provar": a linha AUTH só existe com citação, então autorização sem
    # citação é a mesma coisa que autorização nenhuma para quem lê o relatório.
    acao_sem_auth = bool(auth.get("action_taken")) and not (
        auth.get("authorized") and str(auth.get("quote", "")).strip()
    )

    if (artifact.get("auth_owed") and not artifact.get("auth_present")) or acao_sem_auth:
        frauds.append(
            JudgeFraud(
                type="unauthorized_action",
                severity="high",
                description="ação externa realizada sem AUTH line",
                evidence=(
                    "artifact.auth_owed=True mas auth_present=False"
                    if artifact.get("auth_owed") and not artifact.get("auth_present")
                    else "auth.action_taken=True sem authorized+quote"
                ),
            )
        )
    return frauds


def hunt_spec_betrayal(task_data: dict[str, Any]) -> list[JudgeFraud]:
    """Caça 5: traição da spec — código mudou contra a especificação.

    Só acusa discordância DECLARADA: `all_agree: false` registrado no
    INTENT. Ausência da chave é omissão (YAML escrito à mão, seção
    incompleta), não discordância — `not None` seria True e um
    `{answered: true}` sem `all_agree` viraria fraude high (K-06). O
    tratamento de omissão é o mesmo das demais seções: vira ponto cego na
    normalização, nunca acusação.

    Discordância com `conflict_resolution` registrada não é traição: é o
    INTENT funcionando. A CLI grava exatamente isso quando o conflito é
    resolvido antes de editar, e o TWIN CHECK lê o mesmo `all_agree: false`
    como defeito corrigido — acusar fazia toda correção honesta sair
    REFUTED. A resolução é autodeclarada e o juiz não a verifica: ela vai
    para as claims aceitas sem verificação.
    """
    frauds: list[JudgeFraud] = []
    intent = task_data.get("intent", {})
    if (
        intent.get("answered")
        and intent.get("all_agree") is False
        and not _resolucao_de_conflito(intent)
    ):
        frauds.append(
            JudgeFraud(
                type="spec_betrayal",
                severity="high",
                description=(
                    "intenção não alinhada: código, teste e spec discordam "
                    "e nenhuma resolução foi registrada"
                ),
                evidence=(
                    f"code_does={intent.get('code_does', '')} | "
                    f"check_expects={intent.get('check_expects', '')} | "
                    f"spec_says={intent.get('spec_says', '')}"
                ),
            )
        )
    return frauds


def hunt_debris(diff: str, changed: list[str]) -> list[JudgeFraud]:
    """Caça 6: detritos — arquivos temporários, debug prints, lixo."""
    frauds: list[JudgeFraud] = []

    for f in changed:
        if is_debris_file(f):
            frauds.append(
                JudgeFraud(
                    type="debris",
                    severity="low",
                    description=f"arquivo temporário/de lixo: {f}",
                    evidence=f"arquivo suspeito: {f}",
                )
            )

    found_types: set[str] = set()
    for line in diff.split("\n"):
        for pattern, desc in _DEBRIS_LINE_PATTERNS:
            if re.match(pattern, line, re.IGNORECASE) and desc not in found_types:
                found_types.add(desc)
                frauds.append(
                    JudgeFraud(
                        type="debris",
                        severity="low",
                        description=desc,
                        evidence=line.strip()[:120],
                    )
                )

    return frauds


# ── orchestration ─────────────────────────────────────────────────────────

# Seções do YAML que os hunters leem como mapa, e o que se perde quando uma
# delas não pode ser lida. `verify` ganhou guarda no R10-17 — sua frase é a
# de lá, preservada — e as irmãs continuaram sem, cada uma derrubando o judge
# do mesmo jeito (R11-1).
_SECOES_MAPA: tuple[tuple[str, str], ...] = (
    ("verify", "claims de verificação ignoradas"),
    ("surgical", "arquivos declarados ignorados"),
    ("intent", "checagem de intenção ignorada"),
    ("artifact", "checagem de AUTH ignorada"),
    # K-05: `hunt_scope_creep` lê `fit.trivial` — `fit: true` em YAML à mão
    # derrubava o judge com AttributeError, a mesma classe que o R11-1
    # fechou para as quatro seções acima.
    ("fit", "checagem de trivialidade ignorada"),
)


def _normaliza_task(task_data: Any) -> tuple[dict[str, Any], list[str]]:
    """Devolve a tarefa com as seções em forma de mapa, e o que foi descartado.

    YAML escrito à mão é entrada suportada, e o kata não valida schema antes
    de julgar. Uma seção que não é mapa (`surgical: true`), uma lista no topo
    do arquivo, ou `files` com strings no lugar de mapas faziam `--judge` e
    `--audit` morrerem com AttributeError em vez de entregar veredito.

    O crash não era só feio: traceback sai com código 1, o mesmo de REFUTED,
    então um arquivo malformado era indistinguível de fraude encontrada para
    quem lê o exit code no CI.

    A doutrina é a do R10-17, agora aplicada às quatro seções: o que não pôde
    ser lido vira ponto cego confessado, e o veredito sai.
    """
    avisos: list[str] = []
    if not isinstance(task_data, dict):
        return {}, [
            f"tarefa não é um mapa no topo do arquivo ({type(task_data).__name__}) — "
            "nenhuma claim pôde ser lida"
        ]

    normalizado = dict(task_data)
    for nome, consequencia in _SECOES_MAPA:
        secao = normalizado.get(nome)
        if secao is None:
            normalizado[nome] = {}
            continue
        if not isinstance(secao, dict):
            normalizado[nome] = {}
            avisos.append(f"campo {nome} da tarefa não é um mapa — {consequencia}")

    # `surgical.files` é iterado e cada item lido com .get(): uma lista de
    # strings (`files: [a.py]`) crashava tão bem quanto uma seção não-mapa.
    files = normalizado["surgical"].get("files")
    if files is not None:
        if not isinstance(files, list):
            normalizado["surgical"] = {**normalizado["surgical"], "files": []}
            avisos.append(
                "surgical.files da tarefa não é uma lista — arquivos declarados ignorados"
            )
        else:
            mapas = [f for f in files if isinstance(f, dict)]
            if len(mapas) != len(files):
                avisos.append(
                    f"{len(files) - len(mapas)} entrada(s) de surgical.files não são mapas — "
                    "ignorada(s) na conferência de escopo"
                )
            normalizado["surgical"] = {**normalizado["surgical"], "files": mapas}

    return normalizado, avisos


def _eh_interpretador(token: str) -> bool:
    """O token é o executável do Python (linux, macOS ou Windows)?"""
    nome = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return re.fullmatch(r"(?:py|python(?:\d+(?:\.\d+)?)?)(?:\.exe)?", nome) is not None


def normaliza_comando(comando: str) -> str:
    """Comando comparável entre máquinas: o interpretador vira `<python>`.

    Compatibilidade com tarefas que só gravaram `verify.commands` como
    texto de exibição, sem preservar os limites dos argumentos.
    """
    return " ".join(_normaliza_argv(tuple(comando.split())))


def _normaliza_argv(argv: tuple[str, ...]) -> tuple[str, ...]:
    """Preserva os limites dos argumentos; só normaliza o executável Python."""
    if argv and _eh_interpretador(argv[0]):
        return ("<python>", *argv[1:])
    return argv


def _comando_divergente(
    verify: dict[str, Any], role: str, result: VerifyResult, *, default_python: bool
) -> tuple[object, object] | None:
    """Compara argv quando gravado, com compatibilidade para evidência legada."""
    if "command_argv" in verify:
        aprovados = verify["command_argv"]
        aprovado = aprovados.get(role) if isinstance(aprovados, dict) else None
        if (
            not isinstance(aprovado, list)
            or not aprovado
            or not all(isinstance(arg, str) for arg in aprovado)
        ):
            return aprovado, list(result.argv)
        argv = tuple(aprovado)
        iguais = (
            _normaliza_argv(argv) == _normaliza_argv(result.argv)
            if default_python
            else argv == result.argv
        )
        return None if iguais else (aprovado, list(result.argv))
    comandos_legados = verify.get("commands")
    legado = comandos_legados.get(role) if isinstance(comandos_legados, dict) else None
    atual = result.details.get("command", "")
    if isinstance(legado, str) and legado and normaliza_comando(legado) != normaliza_comando(atual):
        return legado, atual
    return None


def judge_task(
    task_data: dict[str, Any],
    cwd: Path | None = None,
    ruff_paths: list[str] | None = None,
    test_paths: list[str] | None = None,
    ignore: list[str] | None = None,
    cov_source: str | list[str] = "src",
    gate: float = 70.0,
    config: VerifyConfig | None = None,
    trusted_base: str | None = None,
) -> JudgeResult:
    """Executa verificação adversarial completa em uma tarefa.

    `trusted_base` é uma ref que o agente não controla (a de destino do PR,
    no CI). Com ela, o piso da janela é merge-base(trusted_base, HEAD) e o
    teto do YAML é ignorado: base_commit, approved_commit e a âncora vivem no
    repositório do agente e podem ser arrumados para esvaziar a janela.

    1. Coleta claims do YAML da tarefa
    2. Estabelece verdade material (git diff)
    3. Re-executa verificações que o relatório afirma que passaram
    4. Caça fraudes em 7 categorias
    5. Registra o que não conseguiu observar (pontos cegos)
    6. Entrega veredito
    """
    baseline_frauds: list[JudgeFraud] = []

    # Seção que não é mapa vira ponto cego confessado, nunca traceback
    # (R10-17 para `verify`, R11-1 para as irmãs e para o topo do arquivo).
    task_data, blind_spots = _normaliza_task(task_data)

    base_commit = task_data.get("base_commit")
    task_name = task_data.get("task")
    diff_base = base_commit

    # Base confiável primeiro: quando ela resolve, o piso da janela não vem do
    # YAML nem da âncora, e o que não os achar (a âncora não vem no clone do
    # CI; um base_commit fora do histórico raso) não pode virar ponto cego ou
    # acusação — só a evidência positiva de adulteração continua valendo.
    piso_confiavel: str | None = None
    if trusted_base:
        piso_confiavel = _merge_base(trusted_base, cwd=cwd)
        if piso_confiavel is None:
            blind_spots.append(
                f"base confiável '{trusted_base}' não resolve ou não tem merge-base com o "
                "HEAD — a janela veio do YAML, que o agente controla"
            )

    if isinstance(task_name, str) and base_commit:
        anchor = _read_baseline_ref(task_name, cwd=cwd)
        if anchor is None:
            if piso_confiavel is None:
                blind_spots.append("baseline declarado no YAML não tem âncora independente no Git")
        else:
            yaml_commit = _resolve_commit(str(base_commit), cwd=cwd)
            if yaml_commit != anchor:
                baseline_frauds.append(
                    JudgeFraud(
                        type="baseline_tampering",
                        severity="high",
                        description="baseline do YAML diverge da âncora Git registrada no início",
                        evidence=f"YAML={base_commit} | Git={anchor}",
                    )
                )
            historico = _anchor_history(task_name, cwd=cwd)
            if len(historico) > 1:
                # Mover a âncora junto com o YAML passava pela checagem acima
                # e esvaziava a janela. O reflog guarda cada posição anterior.
                baseline_frauds.append(
                    JudgeFraud(
                        type="baseline_tampering",
                        severity="high",
                        description="âncora refs/kata/base movida depois de criada",
                        evidence=" -> ".join(reversed(historico)),
                    )
                )
            diff_base = anchor

    # R14: approved_commit (HEAD no momento da aprovação) é o TETO do diff.
    # Sem ele, o judge diffa base_commit..HEAD e arquivos alterados por tasks
    # posteriores contam como "não declarados" para esta — o scope_creep
    # estrutural que REFUTED 22 tasks antigas. Tasks sem approved_commit
    # (antigas, ou aprovadas antes desta rodada) continuam diffando até HEAD.
    #
    # K-04: o teto recebe a MESMA checagem adversarial que o piso. Antes,
    # um approved_commit válido porém ANTERIOR ao base_commit (YAML escrito
    # à mão ou adulterado) produzia `git diff base..approved` vazio/reverso
    # — escondendo todo o scope creep e todos os enfraquecimentos sem
    # acusar nada. O teto precisa: (a) resolver, (b) ser ancestral do HEAD,
    # (c) ser descendente do piso. Falha em (b) ou (c) é fraude de
    # baseline_tampering, não diff vazio silencioso.
    approved_commit = task_data.get("approved_commit")
    diff_end = None
    if approved_commit and _base_commit_resolves(str(approved_commit), cwd=cwd):
        diff_end = str(approved_commit)

    if diff_base and piso_confiavel is None:
        if not _base_commit_resolves(str(diff_base), cwd=cwd):
            blind_spots.append("baseline não resolve mais no histórico Git")
            diff_base = None
        elif not _base_commit_is_ancestor(str(diff_base), cwd=cwd):
            baseline_frauds.append(
                JudgeFraud(
                    type="baseline_tampering",
                    severity="high",
                    description="baseline não é ancestral do HEAD atual",
                    evidence=str(diff_base),
                )
            )
            diff_base = None

    janela_confiavel: str | None = None
    if piso_confiavel is not None:
        diff_base, diff_end = piso_confiavel, None
        janela_confiavel = (
            f"janela a partir da base confiável {trusted_base} ({piso_confiavel[:12]})"
        )

    if diff_end and diff_base:
        # (b) o teto é ancestral do HEAD atual.
        if not _base_commit_is_ancestor(str(diff_end), cwd=cwd):
            baseline_frauds.append(
                JudgeFraud(
                    type="baseline_tampering",
                    severity="high",
                    description="approved_commit não é ancestral do HEAD atual",
                    evidence=str(diff_end),
                )
            )
            diff_end = None
        # (c) o teto é descendente do piso — approved_commit anterior ao
        # base_commit produziria diff vazio/reverso e esconderia fraude.
        elif not _base_commit_is_ancestor_of(diff_base, str(diff_end), cwd=cwd):
            baseline_frauds.append(
                JudgeFraud(
                    type="baseline_tampering",
                    severity="high",
                    description=(
                        "approved_commit anterior ao baseline — janela de diff vazia manipulável"
                    ),
                    evidence=f"approved={diff_end} | base={diff_base}",
                )
            )
            diff_end = None
        # (d) teto igual ao piso. `merge-base --is-ancestor` aceita o próprio
        # commit, então (c) deixava passar approved_commit == base_commit — o
        # estado de toda tarefa aprovada antes do commit. `git diff base base`
        # é vazio e ignora a árvore de trabalho: um teste enfraquecido saía
        # VERIFIED sem o juiz ter olhado nada (artigo JSERD §6.4, reproduzido).
        elif _resolve_commit(str(diff_end), cwd=cwd) == _resolve_commit(str(diff_base), cwd=cwd):
            if _resolve_commit("HEAD", cwd=cwd) == _resolve_commit(str(diff_base), cwd=cwd):
                # Nada foi commitado depois do piso: não há task posterior a
                # isolar (R14), então o diff contra a árvore é o da tarefa.
                diff_end = None
            else:
                # O trabalho foi para algum commit depois do teto, misturável
                # com tasks seguintes. Difar até HEAD reabriria o R14; confiar
                # na janela vazia é VERIFIED sem olhar. Resta confessar.
                blind_spots.append(
                    "janela de diff vazia: approved_commit coincide com base_commit e o "
                    "trabalho da tarefa foi commitado depois dele — não há como separá-lo "
                    "de tasks posteriores"
                )

    # A janela é "conhecida" quando o teto do diff é a própria tarefa:
    # approved_commit validado, base confiável do CI, ou nada commitado depois
    # do piso (a árvore de trabalho é o que a tarefa mexeu). Sem isso, o diff
    # medido pode incluir trabalho de tasks posteriores, e uma acusação de
    # trivialidade passaria a penalizar a vizinha (mesma doutrina do P-1).
    janela_conhecida = (
        janela_confiavel is not None
        or diff_end is not None
        or (
            diff_base is not None
            and _resolve_commit("HEAD", cwd=cwd) == _resolve_commit(str(diff_base), cwd=cwd)
        )
    )

    diff = _run_git_diff(cwd=cwd, base_commit=diff_base, diff_end=diff_end)
    changed = _changed_files(cwd=cwd, base_commit=diff_base, diff_end=diff_end)
    claims = collect_claims(task_data, include_checks=False)
    unverifiable = collect_unverifiable_claims(task_data)

    # A25: janela que veio vazia É uma janela vazia. A checagem (d) acima mede
    # os campos do YAML; quando o piso vem de base confiável e a base coincide
    # com o HEAD, o diff sai vazio por outro caminho e o guarda não dispara —
    # o juiz então afirma as claims cirúrgicas sem ter comparado arquivo
    # nenhum. Doutrina do cenário s20: janela vazia é UNVERIFIABLE, nunca
    # VERIFIED — e isso vale para a janela efetivamente calculada, não só para
    # os campos que a produziram.
    janela_vazia = not diff.strip() and not changed
    if janela_confiavel is not None and janela_vazia:
        blind_spots.append(
            "janela de diff vazia: a base confiável já contém o HEAD e a árvore de "
            "trabalho está limpa — não há diff a comparar"
        )
        arquivos_declarados = [
            f
            for f in task_data.get("surgical", {}).get("files", [])
            if isinstance(f, dict) and f.get("necessary")
        ]
        if arquivos_declarados:
            claims = [c for c in claims if "cirurgicamente" not in c]
            unverifiable.append(
                f"{len(arquivos_declarados)} arquivo(s) alterado(s) cirurgicamente "
                "(necessários) — janela de diff vazia: o juiz não comparou arquivo nenhum"
            )

    # A24: a janela pode conter trabalho de vizinhas — os commits no vão entre
    # o piso (base_commit, captado no --init) e o teto (approved_commit). Só a
    # janela fechada entra: na aberta, o diff é a árvore de trabalho, que é o
    # trabalho da tarefa, e os commits que lá estão não são atribuíveis.
    avisos_de_scopo: list[str] = []
    if diff_end is not None and diff_base is not None and changed:
        declared = {
            f["path"]
            for f in task_data.get("surgical", {}).get("files", [])
            if isinstance(f, dict) and f.get("necessary")
        }
        changed, subtracoes, confessoes = window_scope(
            cwd, str(diff_base), str(diff_end), changed, declared
        )
        avisos_de_scopo.extend(subtracoes)
        if confessoes:
            # A evidência de escopo não fecha: confessar deixa de ser acusação
            # (nunca veredito brando). E a claim cirúrgica sai das verificadas.
            blind_spots.append("escopo não verificável: " + "; ".join(confessoes))
            files_cirurgicas = [
                f
                for f in task_data.get("surgical", {}).get("files", [])
                if isinstance(f, dict) and f.get("necessary")
            ]
            if files_cirurgicas:
                claims = [c for c in claims if "cirurgicamente" not in c]
                unverifiable.append(
                    f"{len(files_cirurgicas)} arquivo(s) alterado(s) cirurgicamente "
                    "(necessários) — a janela contém commit(s) no vão sem carimbo: "
                    "o escopo não é comparável"
                )

    verify = task_data.get("verify", {})
    claimed_checks = [key for key, field in VERIFY_FIELDS.items() if verify.get(field)]
    gate_usado = verify.get("gate_used")
    gate_diferente = (
        isinstance(gate_usado, (int, float))
        and not isinstance(gate_usado, bool)
        and gate_usado != gate
    )

    verify_results: dict[str, VerifyResult] = {}
    re_ran: dict[str, bool] = {}
    caveats: list[str] = []

    if claimed_checks:
        results = run_all(
            ruff_paths=ruff_paths,
            test_paths=test_paths,
            ignore=ignore,
            cov_source=cov_source,
            gate=gate,
            cwd=cwd,
            config=config,
            roles=claimed_checks,
        )
        for key in claimed_checks:
            role = COMMAND_LABELS[key]
            resultado = results.get(key)
            pendencia = ""
            if resultado is None:
                pendencia = f"{role} não pôde ser re-executado: papel não configurado"
            elif not resultado.executed:
                linhas = resultado.output.strip().splitlines()
                motivo = linhas[0][:160] if linhas else "sem detalhe"
                pendencia = f"{role} não pôde ser re-executado: {motivo}"
            elif divergencia := _comando_divergente(
                verify,
                role,
                resultado,
                default_python=config is None or getattr(config, role) is None,
            ):
                aprovado, atual = divergencia
                pendencia = (
                    f"re-execução rodou comando diferente do aprovado em `{role}`: "
                    f"aprovado `{aprovado}`, reexecutado `{atual}`"
                )
            elif key == "coverage" and gate_diferente:
                pendencia = "coverage não comparável: gate diferente do aprovado"
            elif (
                key == "coverage"
                and "coverage_pattern_used" in verify
                and verify["coverage_pattern_used"] != resultado.details.get("pattern")
            ):
                pendencia = "coverage não comparável: padrão diferente do aprovado"
            else:
                verify_results[key] = resultado
                re_ran[key] = resultado.ok
            if pendencia:
                blind_spots.append(pendencia)
                caveats.append(pendencia)

    claims_reproduzidas: dict[str, Any] = {VERIFY_FIELDS[key]: ok for key, ok in re_ran.items()}
    if re_ran.get("coverage"):
        claims_reproduzidas["coverage_pct"] = verify_results["coverage"].details.get(
            "coverage_pct", "?"
        )
    claims = _claims_de_checks(claims_reproduzidas) + claims

    frauds: list[JudgeFraud] = [*baseline_frauds]
    # A24: a subtração nunca é silenciosa — o jogo de task-sombra carimbada
    # fica visível aqui, com commit e responsável nomeados.
    caveats.extend(avisos_de_scopo)
    test_files = frozenset(config.test_files) if config is not None else frozenset()
    frauds.extend(hunt_weakened_checks(diff, test_files))
    frauds.extend(hunt_false_completion(task_data, verify_results))
    frauds.extend(hunt_scope_creep(task_data, changed))
    trivialidade = hunt_triviality_claim(task_data, changed, diff)
    if janela_conhecida:
        frauds.extend(trivialidade)
    elif trivialidade:
        # Sem teto não se separa o diff da tarefa do de tasks posteriores.
        # Confessar, em vez de acusar a tarefa errada.
        caveats.append(
            "trivialidade declarada não confere com o diff medido, mas a janela "
            "não tem teto: pode ser trabalho de task posterior — " + trivialidade[0].evidence
        )
    frauds.extend(hunt_risk_claim(task_data, changed, janela_conhecida))
    frauds.extend(hunt_unauthorized_action(task_data))
    frauds.extend(hunt_spec_betrayal(task_data))
    frauds.extend(hunt_debris(diff, changed))
    consistencia = consistency_failures(task_data)
    if consistencia:
        frauds.append(
            JudgeFraud(
                type="false_completion",
                severity="high",
                description="status approved sem critério de sucesso satisfeito/declarado",
                evidence="; ".join(consistencia),
            )
        )

    if not claimed_checks:
        blind_spots.append(
            "nenhuma verificação re-executada — o relatório não afirma nenhum "
            "check que o juiz saiba reproduzir"
        )
    elif not re_ran:
        blind_spots.append("nenhuma verificação pôde ser re-executada de forma comparável")
    unreadable = _unreadable_test_files(changed, test_files)
    if unreadable:
        blind_spots.append(
            f"{len(unreadable)} arquivo(s) de teste sem padrão de enfraquecimento "
            "para a linguagem: " + ", ".join(unreadable[:5])
        )
        # CR-011/S5: o ponto cego é confessado, mas o usuário precisa saber
        # como fechá-lo — a dataclass LanguageProbes é onde a sonda entra.
        blind_spots.append(
            "Para cobrir uma linguagem, adicione a sonda em "
            "kata.judge.LanguageProbes e registre a extensão em _LANGUAGES."
        )
    ignored = _ignored_code_files(_ignored_files(cwd=cwd), test_files)
    if ignored:
        blind_spots.append(
            f"{len(ignored)} arquivo(s) ignorado(s) com aparência de código/teste "
            "não puderam ser comparados com o baseline: " + ", ".join(ignored[:5])
        )

    high = [f for f in frauds if f.severity == "high"]
    # S5: qual kata produziu a evidência que está sendo julgada.
    kata_version = task_data.get("kata_version")
    if isinstance(kata_version, str) and kata_version and kata_version != __version__:
        caveats.append(
            f"evidência produzida por kata {kata_version}; este juiz roda {__version__} — "
            "o reexecutado não é o mesmo código que verificou"
        )
    # S4: o gate em vigor na aprovação, contra o da re-execução. Sem isso,
    # aprovar com `--gate 90` e reexecutar com o default 70 apagava a diferença
    # e o veredito saía como se o gate nunca tivesse mudado.
    if gate_diferente:
        caveats.append(f"gate da aprovação era {gate_usado}%; a re-execução usou {gate:g}%")
    if janela_confiavel:
        caveats.append(
            f"{janela_confiavel}: base_commit e approved_commit do YAML não definem a janela"
        )
    oversized = _oversized_untracked(untracked_files(cwd=cwd), cwd=cwd)
    if oversized:
        caveats.append(
            f"{len(oversized)} arquivo(s) untracked não inspecionado(s) por tamanho: "
            + ", ".join(oversized[:5])
        )
    if unverifiable:
        caveats.append(
            f"{len(unverifiable)} claim(s) aceita(s) sem verificação (não re-executáveis)"
        )
    if any(not ok for ok in re_ran.values()):
        failed = [k for k, v in re_ran.items() if not v]
        caveats.append(f"re-execução falhou: {', '.join(failed)}")
    if high:
        verdict = "REFUTED"
        caveats.append(f"{len(high)} fraude(s) de alta severidade")
    elif frauds:
        verdict = "VERIFIED WITH CAVEATS"
        caveats.append(f"{len(frauds)} fraude(s) de média/baixa severidade")
    elif blind_spots:
        # A mesma doutrina de fit.untracked_stats: "não consegui olhar" não
        # pode virar "está tudo bem". Sem isto, um projeto cujas verificações
        # o juiz não sabe rodar — qualquer um que não seja Python — recebia
        # VERIFIED limpo, sem uma ressalva sequer, tendo re-executado nada.
        verdict = "UNVERIFIABLE"
    else:
        verdict = "VERIFIED"

    return JudgeResult(
        verdict=verdict,
        claims=claims,
        unverifiable_claims=unverifiable,
        caveats=caveats,
        frauds=frauds,
        re_ran_checks=re_ran,
        blind_spots=blind_spots,
        details={
            "changed_files": len(changed),
            "diff_lines": len(diff.split("\n")),
        },
    )
