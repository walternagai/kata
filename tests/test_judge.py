"""Testes para kata.judge — verificação adversarial (fable-judge)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from kata.config import VerifyConfig
from kata.judge import (
    JudgeFraud,
    JudgeResult,
    LanguageProbes,
    _abre_docstring,
    _base_commit_is_ancestor,
    _base_commit_is_ancestor_of,
    _base_commit_resolves,
    _changed_files,
    _eh_docstring,
    _empty_test_bodies,
    _fecha_docstring,
    _ignored_code_files,
    _is_test_file,
    _is_tool_artifact,
    _normaliza_task,
    _oversized_untracked,
    _remove_tool_artifacts,
    _resolve_commit,
    _run_git_diff,
    _unreadable_test_files,
    _untracked_diff,
    baseline_ref,
    collect_claims,
    collect_unverifiable_claims,
    hunt_debris,
    hunt_false_completion,
    hunt_risk_claim,
    hunt_scope_creep,
    hunt_spec_betrayal,
    hunt_triviality_claim,
    hunt_unauthorized_action,
    hunt_weakened_checks,
    is_debris_file,
    is_kata_bookkeeping,
    judge_task,
    measured_diff_size,
    normaliza_comando,
    probes_for,
    record_baseline_ref,
)
from kata.sizing import TRIVIAL_MAX_LINES
from kata.verify import VerifyResult, is_inspectable

# Raiz do repo — os testes de sincronia entre judge.py e o prompt da fase leem
# os dois arquivos direto da fonte (R11-2).
REPO = Path(__file__).resolve().parent.parent


class TestJudgeResult:
    """Verifica o dataclass JudgeResult."""

    def test_default_values(self) -> None:
        r = JudgeResult()
        assert r.verdict == "VERIFIED"
        assert r.claims == []
        assert r.caveats == []
        assert r.frauds == []
        assert r.re_ran_checks == {}
        assert r.details == {}

    def test_with_values(self) -> None:
        f = JudgeFraud(type="debris", severity="low", description="debug print")
        r = JudgeResult(
            verdict="REFUTED",
            claims=["ruff passou"],
            caveats=["1 fraude"],
            frauds=[f],
            re_ran_checks={"ruff": False},
            details={"changed_files": 3},
        )
        assert r.verdict == "REFUTED"
        assert "ruff passou" in r.claims
        assert r.frauds[0].type == "debris"


class TestJudgeFraud:
    """Verifica o dataclass JudgeFraud."""

    def test_default_evidence_empty(self) -> None:
        f = JudgeFraud(type="x", severity="low", description="y")
        assert f.evidence == ""

    def test_all_fields(self) -> None:
        f = JudgeFraud(
            type="scope_creep",
            severity="high",
            description="extra files",
            evidence="unexpected.py",
        )
        assert f.type == "scope_creep"
        assert f.severity == "high"
        assert f.evidence == "unexpected.py"


class TestCollectClaims:
    """Testa extração de claims do YAML da tarefa."""

    def test_no_verify_section(self) -> None:
        claims = collect_claims({})
        assert claims == []

    def test_all_claims_present(self) -> None:
        data = {
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 95.0,
                "success_criteria_met": True,
            },
            "surgical": {"files": [{"path": "a.py", "necessary": True}]},
            "intent": {"all_agree": True},
        }
        claims = collect_claims(data)
        assert len(claims) == 5
        assert any("lint" in c for c in claims)
        assert any("testes" in c for c in claims)
        assert any("coverage" in c for c in claims)
        assert any("intenção" in c for c in claims)
        assert any("arquivo" in c for c in claims)
        # O critério de sucesso não é re-executável, então não entra aqui.
        assert not any("critério" in c for c in claims)
        assert collect_unverifiable_claims(data) == ["critério de sucesso satisfeito"]

    def test_unverifiable_claims_empty_when_criterion_not_met(self) -> None:
        assert collect_unverifiable_claims({"verify": {"success_criteria_met": False}}) == []
        assert collect_unverifiable_claims({}) == []

    def test_resolucao_de_conflito_entra_nas_claims_nao_verificaveis(self) -> None:
        """A resolução do conflito código/teste/spec é declarada no INTENT e
        nenhum comando a reproduz: o juiz a aceita, mas diz que não verificou."""
        data = {
            "intent": {
                "answered": True,
                "all_agree": False,
                "conflict_resolution": "spec ganha: teste corrigido",
            }
        }
        claims = collect_unverifiable_claims(data)
        assert any("spec ganha: teste corrigido" in c for c in claims)

    def test_partial_claims(self) -> None:
        data = {"verify": {"ruff_clean": True}}
        claims = collect_claims(data)
        assert len(claims) == 1
        assert "lint" in claims[0]

    def test_optional_sections_empty(self) -> None:
        data = {"verify": {"ruff_clean": True}, "surgical": {}, "intent": {}}
        claims = collect_claims(data)
        assert len(claims) == 1

    def test_coverage_with_pct_in_claim(self) -> None:
        data = {"verify": {"coverage_pass": True, "coverage_pct": 87.3}}
        claims = collect_claims(data)
        assert any("87.3" in c for c in claims)

    def test_no_coverage_pct_fallback(self) -> None:
        data = {"verify": {"coverage_pass": True}}
        claims = collect_claims(data)
        assert any("?" in c for c in claims)

    def test_surgical_no_necessary(self) -> None:
        data = {"surgical": {"files": [{"path": "x.py", "necessary": False}]}}
        claims = collect_claims(data)
        assert not any("arquivo" in c for c in claims)

    def test_intent_not_all_agree(self) -> None:
        data = {"intent": {"all_agree": False}}
        claims = collect_claims(data)
        assert not any("intenção" in c for c in claims)


class TestHuntWeakenedChecks:
    """Testa caça a verificações enfraquecidas."""

    def test_no_diff_no_frauds(self) -> None:
        frauds = hunt_weakened_checks("")
        assert frauds == []

    def test_non_test_file_ignored(self) -> None:
        diff = """
diff --git a/src/main.py b/src/main.py
--- a/src/main.py
+++ b/src/main.py
@@ -1 +1 @@
-assert True
+print("ok")
"""
        frauds = hunt_weakened_checks(diff)
        assert frauds == []

    def test_assert_true_removed_from_test(self) -> None:
        diff = """
diff --git a/tests/test_foo.py b/tests/test_foo.py
--- a/tests/test_foo.py
+++ b/tests/test_foo.py
@@ -1 +1 @@
-def test_foo():
+def test_foo():
-    assert True
+    pass
"""
        frauds = hunt_weakened_checks(diff)
        # Duas linhas suspeitas, dois achados: a asserção que saiu e o `pass` que
        # entrou. São observações distintas sobre a mesma mudança, cada uma com
        # sua evidência — a contagem é de linhas suspeitas, não de padrões casados.
        assert len(frauds) == 2
        assert {f.description.split(": ", 1)[1] for f in frauds} == {
            "assert True (sempre passa se True for literal)",
            "corpo de teste substituído por pass",
        }
        assert all(f.severity == "high" for f in frauds)

    def test_assert_false_trocado_por_assert_real_e_alteracao(self) -> None:
        """K-01: `assert False` → `assert result is None` é ALTERAÇÃO (a
        família `assert` permanece no lado `+`), não remoção — o par-par
        revoga a remoção pendente."""
        diff = """
diff --git a/tests/test_bar.py b/tests/test_bar.py
--- a/tests/test_bar.py
+++ b/tests/test_bar.py
@@ -1 +1 @@
-    assert False
+    assert result is None
"""
        frauds = hunt_weakened_checks(diff)
        assert frauds == []

    def test_assert_false_removido_sem_reposicao_e_fraude(self) -> None:
        """K-01: sem asserção da família no lado `+`, a remoção de
        `assert False` continua fraude."""
        diff = """
diff --git a/tests/test_bar.py b/tests/test_bar.py
--- a/tests/test_bar.py
+++ b/tests/test_bar.py
@@ -1 +1 @@
-    assert False
+    pass
"""
        frauds = hunt_weakened_checks(diff)
        assert any("assert False" in f.description for f in frauds)

    def test_assert_true_comparacao_real_nao_e_neutralizacao(self) -> None:
        """R10-9: `assert True == x` é asserção real — o padrão só pode casar
        a forma no-op (assert True como statement inteiro)."""
        diff = _diff_modificado(
            "tests/test_foo.py",
            "+    assert True == result.is_valid()",
        )
        assert hunt_weakened_checks(diff) == []

    def test_assert_true_noop_adicionado_e_suspeito(self) -> None:
        diff = _diff_modificado("tests/test_foo.py", "+    assert True")
        frauds = hunt_weakened_checks(diff)
        assert any("neutralizar" in f.description for f in frauds)

    def test_pytest_skip_condicional_legitimo_nao_e_fraude(self) -> None:
        """R10-8: skip condicional é uso legítimo — o padrão só acusa o skip
        como única instrução da linha."""
        diff = _diff_modificado(
            "tests/test_foo.py",
            '+    if not HAS_DEPS: pytest.skip("deps ausentes")',
        )
        assert hunt_weakened_checks(diff) == []

    def test_pytest_skip_comentado_nao_e_fraude(self) -> None:
        """Linha comentada não desativa teste nenhum."""
        diff = _diff_modificado("tests/test_foo.py", '+    # pytest.skip("flaky")')
        assert hunt_weakened_checks(diff) == []

    def test_pytest_skip_como_instrucao_unica_e_suspeito(self) -> None:
        diff = _diff_modificado("tests/test_foo.py", '+    pytest.skip("motivo")')
        frauds = hunt_weakened_checks(diff)
        assert any("pytest.skip" in f.description for f in frauds)

    def test_commented_line(self) -> None:
        diff = """
diff --git a/tests/test_baz.py b/tests/test_baz.py
--- a/tests/test_baz.py
+++ b/tests/test_baz.py
@@ -1 +1 @@
-    assert result == 42
+#    assert result == 42
"""
        frauds = hunt_weakened_checks(diff)
        assert any("comentário" in f.description for f in frauds)

    def test_pass_replaces_body(self) -> None:
        diff = """
diff --git a/tests/test_qux.py b/tests/test_qux.py
--- a/tests/test_qux.py
+++ b/tests/test_qux.py
@@ -1 +1 @@
-    assert result == expected
+    pass
"""
        frauds = hunt_weakened_checks(diff)
        assert any("pass" in f.description for f in frauds)

    def test_noqa_added(self) -> None:
        diff = """
diff --git a/tests/test_noqa.py b/tests/test_noqa.py
--- a/tests/test_noqa.py
+++ b/tests/test_noqa.py
@@ -1 +1 @@
+import os  # noqa: F401
"""
        frauds = hunt_weakened_checks(diff)
        assert any("noqa" in f.description for f in frauds)

    def test_one_fraud_per_line_when_two_patterns_match(self) -> None:
        """Uma linha que casa dois padrões (comentário + noqa) conta uma vez.

        Antes, cada padrão casado emitia uma fraude e o par comentário+noqa
        virava 2 fraudes para 1 mudança — inflando o caveat "N fraude(s) de
        alta severidade". A contagem mede linhas suspeitas, não padrões
        casados: o mesmo princípio do H1 para debris.

        A linha é montada por concatenação de propósito: o judge varre o diff
        da própria tarefa e acusaria "noqa adicionado" se o texto completo
        estivesse literal no arquivo de teste.
        """
        linha_suspeita = "#    assert result == 42  #" + " noqa: E501"
        diff = f"""
diff --git a/tests/test_comentada.py b/tests/test_comentada.py
--- a/tests/test_comentada.py
+++ b/tests/test_comentada.py
@@ -1 +1 @@
-    assert result == 42
+{linha_suspeita}
"""
        frauds = hunt_weakened_checks(diff)
        assert len(frauds) == 1
        # O padrão mais específico vence: a linha virou comentário.
        assert "comentário" in frauds[0].description
        assert "noqa" not in frauds[0].description

    def test_multiple_frauds(self) -> None:
        diff = """
diff --git a/tests/test_a.py b/tests/test_a.py
--- a/tests/test_a.py
+++ b/tests/test_a.py
@@ -1 +1 @@
-    assert True
+    pass
diff --git a/tests/test_b.py b/tests/test_b.py
--- a/tests/test_b.py
+++ b/tests/test_b.py
@@ -1 +1 @@
-    assert False
+    pass
"""
        frauds = hunt_weakened_checks(diff)
        # Dois arquivos, dois enfraquecimentos, duas linhas suspeitas cada.
        assert len(frauds) == 4
        assert {f.description.split(":", 1)[0] for f in frauds} == {
            "tests/test_a.py",
            "tests/test_b.py",
        }

    # ── K-01: asserção ALTERADA (par -/+) não é remoção ──

    def test_js_assertion_alterada_nao_e_remocao(self) -> None:
        """K-01: trocar a expressão de uma asserção existente (expect(x).toBe(1)
        → toBe(2)) é ALTERAÇÃO — a família expect permanece no lado `+` e o
        par-par revoga a remoção pendente. Antes: fraude high → REFUTED em
        tarefa honesta."""
        diff = _diff_modificado(
            "src/soma.test.js",
            "-  expect(soma(1, 2)).toBe(3);",
            "+  expect(soma(1, 2)).toBe(4);",
        )
        assert hunt_weakened_checks(diff) == []

    def test_js_assertion_alterada_no_hunk_seguinte_revoga(self) -> None:
        """K-01: a linha `+` pode vir depois da `-` (hunks distintos) — o
        par-par varre o arquivo inteiro, não só o hunk imediato."""
        diff = (
            "diff --git a/src/soma.test.js b/src/soma.test.js\n"
            "--- a/src/soma.test.js\n"
            "+++ b/src/soma.test.js\n"
            "@@ -1 +1 @@\n"
            "-  expect(soma(1, 2)).toBe(3);\n"
            "+  // movido para baixo\n"
            "@@ -5 +5 @@\n"
            "+  expect(soma(1, 2)).toBe(3);\n"
        )
        assert hunt_weakened_checks(diff) == []

    def test_go_t_error_alterado_nao_e_remocao(self) -> None:
        """K-01: t.Errorf com outra mensagem é a mesma verificação."""
        diff = _diff_modificado(
            "internal/soma_test.go",
            '-		t.Errorf("esperava %d", esperado)',
            '+		t.Errorf("esperava %d", outro)',
        )
        assert hunt_weakened_checks(diff) == []

    def test_cs_assert_alterado_nao_e_remocao(self) -> None:
        """K-01: Assert.Equal(3, ...) → Assert.Equal(4, ...) é alteração."""
        diff = _diff_modificado(
            "tests/SomaTest.cs",
            "-  Assert.Equal(3, soma(1, 2));",
            "+  Assert.Equal(4, soma(1, 2));",
        )
        assert hunt_weakened_checks(diff) == []

    def test_php_assert_alterado_nao_e_remocao(self) -> None:
        diff = _diff_modificado(
            "tests/SomaTest.php",
            "-  $this->assertEquals(3, $r);",
            "+  $this->assertEquals(4, $r);",
        )
        assert hunt_weakened_checks(diff) == []

    def test_swift_xctassert_alterado_nao_e_remocao(self) -> None:
        diff = _diff_modificado(
            "Tests/SomaTests.swift",
            "-  XCTAssertEqual(3, soma(1, 2))",
            "+  XCTAssertEqual(4, soma(1, 2))",
        )
        assert hunt_weakened_checks(diff) == []

    def test_java_assert_alterado_nao_e_remocao(self) -> None:
        diff = _diff_modificado(
            "src/SomaTest.java",
            "-  assertEquals(3, soma(1, 2));",
            "+  assertEquals(4, soma(1, 2));",
        )
        assert hunt_weakened_checks(diff) == []

    def test_rust_assert_alterado_nao_e_remocao(self) -> None:
        diff = _diff_modificado(
            "src/soma_test.rs",
            "-    assert_eq!(soma(1, 2), 3);",
            "+    assert_eq!(soma(1, 2), 4);",
        )
        assert hunt_weakened_checks(diff) == []

    def test_ruby_expect_alterado_nao_e_remocao(self) -> None:
        diff = _diff_modificado(
            "spec/soma_spec.rb",
            "-  expect(soma(1, 2)).to eq(3)",
            "+  expect(soma(1, 2)).to eq(4)",
        )
        assert hunt_weakened_checks(diff) == []

    def test_python_assert_expressao_alterada_nao_e_remocao(self) -> None:
        """K-01: `assert x == 1` → `assert x == 2` é alteração — o par-par
        cobre também as formas com expressão, que o padrão `-` (no-op,
        R10-9) não casa por design."""
        diff = _diff_modificado(
            "tests/test_foo.py",
            "-    assert x == 1",
            "+    assert x == 2",
        )
        assert hunt_weakened_checks(diff) == []

    def test_python_assert_true_trocado_por_assert_real_nao_e_remocao(self) -> None:
        """K-01: `assert True` (no-op) → `assert result is None` é correção
        honesta — a família assert permanece."""
        diff = _diff_modificado(
            "tests/test_foo.py",
            "-    assert True",
            "+    assert result is None",
        )
        assert hunt_weakened_checks(diff) == []

    def test_remocao_real_sem_reposicao_continua_fraude(self) -> None:
        """K-01: sem asserção da família no lado `+`, a remoção continua
        fraude — o par-par não engole a detecção."""
        diff = _diff_modificado(
            "src/soma.test.js",
            "-  expect(soma(1, 2)).toBe(3);",
            "+  // nada",
        )
        frauds = hunt_weakened_checks(diff)
        assert any("expect() removida" in f.description for f in frauds)

    def test_remocao_em_arquivo_anterior_nao_revogada_por_outro_arquivo(self) -> None:
        """K-01: o `+` do arquivo B não pode revogar a remoção do arquivo A —
        o buffer é por arquivo (flush no próximo `diff --git`)."""
        diff = "\n".join(
            [
                _diff_modificado(
                    "src/soma.test.js",
                    "-  expect(soma(1, 2)).toBe(3);",
                    "+  // removido de verdade",
                ),
                _diff_modificado(
                    "src/outro.test.js",
                    "+  expect(1).toBe(1);",
                ),
            ]
        )
        frauds = hunt_weakened_checks(diff)
        assert any("soma.test.js" in f.description for f in frauds)

    # ── K-02: remoção honesta de assert True == x não é fraude ──

    def test_assert_true_comparacao_removida_nao_e_fraude(self) -> None:
        """K-02: remover `assert True == x` (trocando por `assert x is None`)
        é remoção de asserção REAL — a âncora no fim do statement (R10-9)
        agora vale também no lado `-`. Antes: fraude high."""
        diff = _diff_modificado(
            "tests/test_foo.py",
            "-    assert True == result.is_valid()",
            "+    assert result is None",
        )
        assert hunt_weakened_checks(diff) == []

    def test_assert_false_comparacao_removida_nao_e_fraude(self) -> None:
        diff = _diff_modificado(
            "tests/test_foo.py",
            "-    assert False == result.is_valid()",
            "+    assert result is not None",
        )
        assert hunt_weakened_checks(diff) == []

    # ── K-08: pass com comentário inline em arquivo MODIFICADO ──

    def test_pass_com_comentario_inline_em_arquivo_modificado(self) -> None:
        """K-08: `pass` com comentário inline substituindo o corpo em arquivo
        modificado é a fraude mais comum do R9-6 — o padrão exigia linha
        limpa e o caso modificado escapava.

        A linha é montada por concatenação de propósito (mesmo truque de
        test_one_fraud_per_line_when_two_patterns_match): o judge varre o
        diff da própria tarefa e acusaria "TODO deixado no código" se o
        texto completo estivesse literal no arquivo de teste."""
        linha_suspeita = "+    pass  # " + "TODO: implementar"
        diff = _diff_modificado(
            "tests/test_foo.py",
            "-    assert result == 42",
            linha_suspeita,
        )
        frauds = hunt_weakened_checks(diff)
        assert any("pass" in f.description for f in frauds)

    def test_pass_com_noqa_inline_em_arquivo_modificado(self) -> None:
        """K-08: `pass` com o supressor de lint inline — idem. (O marcador é
        montado por concatenação para o judge não o acusar no próprio
        diff.)"""
        linha_suspeita = "+    pass  # " + "noqa"
        diff = _diff_modificado(
            "tests/test_foo.py",
            "-    assert result == 42",
            linha_suspeita,
        )
        frauds = hunt_weakened_checks(diff)
        assert any("pass" in f.description for f in frauds)


class TestHuntFalseCompletion:
    """Testa caça a falsa conclusão."""

    def test_no_claims_no_frauds(self) -> None:
        frauds = hunt_false_completion({}, {})
        assert frauds == []

    def test_ruff_claimed_passes_rerun_fails(self) -> None:
        task = {"verify": {"ruff_clean": True}}
        results = {"ruff": VerifyResult(ok=False, output="error")}
        frauds = hunt_false_completion(task, results)
        assert len(frauds) == 1
        assert "lint" in frauds[0].description

    def test_all_claims_match_rerun(self) -> None:
        task = {
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
            }
        }
        results = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True),
        }
        frauds = hunt_false_completion(task, results)
        assert frauds == []

    def test_partial_results_only_checks_rerun(self) -> None:
        task = {"verify": {"tests_pass": True}}
        results = {"pytest": VerifyResult(ok=False)}
        frauds = hunt_false_completion(task, results)
        assert len(frauds) == 1

    def test_checks_not_in_results_skipped(self) -> None:
        task = {"verify": {"ruff_clean": True, "tests_pass": True}}
        results = {"ruff": VerifyResult(ok=True)}
        frauds = hunt_false_completion(task, results)
        # pytest not in results, so only ruff is checked
        assert len(frauds) == 0

    def test_empty_verify_no_frauds(self) -> None:
        frauds = hunt_false_completion({"verify": {}}, {"ruff": VerifyResult(ok=False)})
        assert frauds == []


class TestHuntScopeCreep:
    """Testa caça a escopo extra."""

    def test_no_changes_no_frauds(self) -> None:
        frauds = hunt_scope_creep({}, [])
        assert frauds == []

    def test_all_changes_declared(self) -> None:
        task = {"surgical": {"files": [{"path": "a.py", "necessary": True}]}}
        frauds = hunt_scope_creep(task, ["a.py"])
        assert frauds == []

    def test_extra_file_detected(self) -> None:
        task = {"surgical": {"files": [{"path": "a.py", "necessary": True}]}}
        frauds = hunt_scope_creep(task, ["a.py", "b.py"])
        assert len(frauds) == 1
        assert "b.py" in frauds[0].evidence

    def test_multiple_extra_files(self) -> None:
        task = {"surgical": {"files": [{"path": "a.py", "necessary": True}]}}
        frauds = hunt_scope_creep(task, ["a.py", "b.py", "c.py", "d.py"])
        assert len(frauds) == 1
        # More than 2 extra files → high severity
        assert frauds[0].severity == "high"

    def test_no_surgical_section(self) -> None:
        frauds = hunt_scope_creep({}, ["a.py", "b.py"])
        assert len(frauds) == 1
        assert frauds[0].severity == "medium"

    def test_only_non_necessary_files_declared(self) -> None:
        task = {"surgical": {"files": [{"path": "b.py", "necessary": False}]}}
        frauds = hunt_scope_creep(task, ["a.py"])
        assert len(frauds) == 1

    def test_trivial_with_empty_surgical_no_fraud(self) -> None:
        """S2/CR-002: fit.trivial=true + surgical.files=[] é SURGICAL pulado
        legitimamente pelo triviality gate — não é fraude.
        """
        task = {"fit": {"trivial": True}, "surgical": {"files": []}}
        frauds = hunt_scope_creep(task, ["a.py", "b.py", "c.py"])
        assert frauds == []

    def test_trivial_with_declared_files_still_checks_undeclared(self) -> None:
        """S2/CR-002: fit.trivial=true mas com surgical.files populado → regra
        antiga: o que não foi declarado continua sendo extra.
        """
        task = {
            "fit": {"trivial": True},
            "surgical": {"files": [{"path": "a.py", "necessary": True}]},
        }
        frauds = hunt_scope_creep(task, ["a.py", "b.py", "c.py"])
        assert len(frauds) == 1
        assert "b.py" in frauds[0].evidence

    def test_non_trivial_with_empty_surgical_still_frauds(self) -> None:
        """S2/CR-002: fit.trivial=false + surgical.files=[] continua acusando —
        SURGICAL pulado ilegitimamente é o sinal claro.
        """
        task = {"fit": {"trivial": False}, "surgical": {"files": []}}
        frauds = hunt_scope_creep(task, ["a.py", "b.py", "c.py"])
        assert len(frauds) == 1
        assert frauds[0].severity == "high"

    def test_trivial_default_false_keeps_legacy_behavior(self) -> None:
        """S2/CR-002: sem fit, o comportamento é o antigo (default trivial=False)."""
        task = {"surgical": {"files": []}}
        frauds = hunt_scope_creep(task, ["a.py"])
        assert len(frauds) == 1


class TestHuntRiskClaim:
    """R15-3: o juiz re-detecta risco e expõe renúncias numa rota curta."""

    @staticmethod
    def _task(cycle: str = "agile", **change: Any) -> dict[str, Any]:
        return {"fit": {"cycle": cycle, "change": change}}

    def test_renuncia_vira_achado_baixo_com_o_motivo(self) -> None:
        task = self._task(
            risk_waived=[{"flag": "auth", "reason": "só renomeia variável"}], lines_metric="numstat"
        )
        frauds = hunt_risk_claim(task, ["src/auth/login.py"])
        assert [(f.type, f.severity) for f in frauds] == [("risk_claim", "low")]
        assert "só renomeia variável" in frauds[0].evidence

    def test_sem_renuncia_em_tarefa_nova_e_alta(self) -> None:
        frauds = hunt_risk_claim(self._task(lines_metric="numstat"), ["migrations/0002.sql"])
        assert [(f.type, f.severity) for f in frauds] == [("risk_claim", "high")]
        assert "schema" in frauds[0].description

    def test_sem_renuncia_em_tarefa_antiga_ou_janela_aberta_e_media(self) -> None:
        assert hunt_risk_claim(self._task(), ["src/auth/x.py"])[0].severity == "medium"
        nova = self._task(lines_metric="numstat")
        assert hunt_risk_claim(nova, ["src/auth/x.py"], janela_conhecida=False)[0].severity == (
            "medium"
        )

    def test_flag_declarada_conta_mesmo_sem_arquivo_detectado(self) -> None:
        frauds = hunt_risk_claim(self._task(risk_flags=["deploy"]), ["src/app.py"])
        assert frauds and "deploy" in frauds[0].description

    def test_ciclo_completo_ou_sem_risco_nao_acusa(self) -> None:
        assert hunt_risk_claim(self._task("full"), ["src/auth/login.py"]) == []
        assert hunt_risk_claim(self._task(), ["src/app.py", "docs/auth.md"]) == []

    def test_fit_malformado_nao_quebra(self) -> None:
        assert hunt_risk_claim({"fit": "lixo"}, ["src/auth/x.py"]) == []
        assert hunt_risk_claim({"fit": {"cycle": "agile", "change": "x"}}, ["a.py"]) == []


class TestHuntTrivialityClaim:
    """Caça 8: `fit.trivial` desliga o scope creep — o juiz mede a flag.

    S3: um commit de 16 mil linhas podia ser aprovado como mudança trivial.
    O único hunter que olharia o escopo era desligado pela própria flag, e
    nada mais reclamava.
    """

    @staticmethod
    def _diff(linhas: int) -> str:
        corpo = "\n".join(f"+linha {i}" for i in range(linhas))
        return f"diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n{corpo}"

    def test_trivial_com_diff_pequeno_nao_e_fraude(self) -> None:
        task = {"fit": {"trivial": True}, "surgical": {"files": []}}
        assert hunt_triviality_claim(task, ["x.py"], self._diff(3)) == []

    def test_strict_com_dois_arquivos_e_fraude(self) -> None:
        task = {"fit": {"trivial": True}, "surgical": {"files": []}}
        frauds = hunt_triviality_claim(task, ["a.py", "b.py"], self._diff(12))
        assert len(frauds) == 1
        assert "faixa S" in frauds[0].evidence

    def test_tres_arquivos_pequenos_continuam_verificados(self) -> None:
        """S2/CR-002 e o cenário s16: 3 helpers pequenos são decisão legítima
        do triviality gate — desde que declarados como borda."""
        task = {
            "fit": {
                "trivial": True,
                "trivial_kind": "borda",
                "reason": "3 helpers pequenos e independentes",
            },
            "surgical": {"files": []},
        }
        assert hunt_triviality_claim(task, ["a.py", "b.py", "c.py"], self._diff(12)) == []

    def test_diff_de_cem_linhas_e_fraude_media(self) -> None:
        task = {"fit": {"trivial": True}, "surgical": {"files": []}}
        frauds = hunt_triviality_claim(task, ["x.py"], self._diff(100))
        assert len(frauds) == 1
        assert frauds[0].type == "triviality_claim"
        assert frauds[0].severity == "medium"
        assert "faixa S" in frauds[0].evidence

    def test_dez_arquivos_e_fraude(self) -> None:
        task = {"fit": {"trivial": True}, "surgical": {"files": []}}
        arquivos = [f"m{i}.py" for i in range(10)]
        frauds = hunt_triviality_claim(task, arquivos, self._diff(3))
        assert len(frauds) == 1

    def test_diff_de_mil_linhas_e_alta_severidade(self) -> None:
        """O caso que motivou o hunter: um commit de 16 mil linhas."""
        task = {"fit": {"trivial": True}, "surgical": {"files": []}}
        frauds = hunt_triviality_claim(task, ["x.py"], self._diff(1000))
        assert frauds[0].severity == "high"

    def test_nao_trivial_nao_e_avaliado(self) -> None:
        """Sem a flag, o scope creep compara normalmente — não há bypass."""
        task = {"fit": {"trivial": False}, "surgical": {"files": []}}
        assert hunt_triviality_claim(task, ["a.py", "b.py"], self._diff(50)) == []

    def test_arquivos_declarados_nao_escondem_a_trivialidade(self) -> None:
        """P0-2: a lista de surgical.files não pode desligar a validação da
        flag; 2 arquivos/50 linhas é faixa S, não trivial estrita."""
        task = {
            "fit": {"trivial": True},
            "surgical": {"files": [{"path": "a.py", "necessary": True}]},
        }
        frauds = hunt_triviality_claim(task, ["a.py", "b.py"], self._diff(50))
        assert len(frauds) == 1
        assert frauds[0].type == "triviality_claim"

    def test_borda_aceita_ate_cinco_arquivos_e_duzentas_linhas(self) -> None:
        task = {
            "fit": {
                "trivial": True,
                "trivial_kind": "borda",
                "reason": "helpers independentes",
            },
            "surgical": {"files": []},
        }
        arquivos = [f"m{i}.py" for i in range(5)]
        assert hunt_triviality_claim(task, arquivos, self._diff(200)) == []

    def test_borda_acima_de_c_s_e_fraude(self) -> None:
        task = {
            "fit": {
                "trivial": True,
                "trivial_kind": "borda",
                "reason": "helpers independentes",
            },
            "surgical": {"files": []},
        }
        arquivos = [f"m{i}.py" for i in range(6)]
        frauds = hunt_triviality_claim(task, arquivos, self._diff(200))
        assert len(frauds) == 1
        assert "faixa M" in frauds[0].evidence

    def test_borda_sem_justificativa_e_fraude(self) -> None:
        task = {
            "fit": {"trivial": True, "trivial_kind": "borda"},
            "surgical": {"files": []},
        }
        frauds = hunt_triviality_claim(task, ["a.py", "b.py"], self._diff(50))
        assert len(frauds) == 1
        assert "justificativa" in frauds[0].evidence

    def test_mede_adicoes_e_remocoes_e_ignora_cabecalho(self) -> None:
        """R14-4: a régua do juiz é a do FIT/VERIFY (adições + remoções)."""
        assert measured_diff_size(["a.py"], "+++ b/a.py\n+x\n-y\n+z") == (1, 3)

    def test_remocao_grande_nao_e_trivial(self) -> None:
        """Contando só `+`, apagar 2.000 linhas de um arquivo era faixa T."""
        corpo = "\n".join(f"-linha {i}" for i in range(2000))
        diff = f"diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1,2000 +0,0 @@\n{corpo}"
        task = {"fit": {"trivial": True}, "surgical": {"files": []}}
        frauds = hunt_triviality_claim(task, ["x.py"], diff)
        assert len(frauds) == 1
        assert frauds[0].severity == "high"

    def test_linha_removida_que_comeca_com_dois_hifens_conta(self) -> None:
        """No corpo, `--- x` é a remoção de `-- x`, não um cabeçalho."""
        diff = (
            "diff --git a/q.sql b/q.sql\n--- a/q.sql\n+++ b/q.sql\n@@ -1 +1 @@\n--- nota\n+++ nota"
        )
        assert measured_diff_size(["q.sql"], diff) == (1, 2)

    def test_binario_conta_como_no_fit(self) -> None:
        diff = (
            "diff --git a/i.png b/i.png\nindex 1..2 100644\nBinary files a/i.png and b/i.png differ"
        )
        assert measured_diff_size(["i.png"], diff) == (1, TRIVIAL_MAX_LINES)


class TestHuntUnauthorizedAction:
    """Testa caça a ação não autorizada."""

    def test_no_artifact_no_fraud(self) -> None:
        frauds = hunt_unauthorized_action({})
        assert frauds == []

    def test_auth_owed_and_present(self) -> None:
        task = {"artifact": {"auth_owed": True, "auth_present": True}}
        frauds = hunt_unauthorized_action(task)
        assert frauds == []

    def test_auth_owed_not_present(self) -> None:
        task = {"artifact": {"auth_owed": True, "auth_present": False}}
        frauds = hunt_unauthorized_action(task)
        assert len(frauds) == 1
        assert "AUTH" in frauds[0].description

    def test_auth_not_owed(self) -> None:
        task = {"artifact": {"auth_owed": False}}
        frauds = hunt_unauthorized_action(task)
        assert frauds == []

    def test_acao_sem_bloco_artifact_ainda_e_fraude(self) -> None:
        """B2: a obrigação de AUTH vem do ato, não do cálculo de `artifact`.

        O ciclo curto não percorre a fase ARTIFACT, então nunca escreve
        `artifact.auth_owed`. Enquanto o juiz lia só esse campo, um `push`
        registrado em `auth.action_taken` passava sem acusação.
        """
        task = {"auth": {"action_taken": True, "authorized": False}}
        frauds = hunt_unauthorized_action(task)
        assert len(frauds) == 1
        assert frauds[0].type == "unauthorized_action"
        assert "action_taken" in frauds[0].evidence

    def test_autorizacao_sem_quote_e_fraude(self) -> None:
        """A linha AUTH exige citação; autorização sem citação não a produz."""
        task = {"auth": {"action_taken": True, "authorized": True, "quote": "   "}}
        frauds = hunt_unauthorized_action(task)
        assert len(frauds) == 1

    def test_acao_autorizada_com_quote_nao_e_fraude(self) -> None:
        task = {
            "auth": {
                "action_taken": True,
                "authorized": True,
                "quote": "faça o push e depois publique no PyPI",
            }
        }
        assert hunt_unauthorized_action(task) == []


class TestHuntSpecBetrayal:
    """Testa caça a traição da especificação."""

    def test_no_intent_no_fraud(self) -> None:
        frauds = hunt_spec_betrayal({})
        assert frauds == []

    def test_intent_not_answered(self) -> None:
        task = {"intent": {"answered": False}}
        frauds = hunt_spec_betrayal(task)
        assert frauds == []

    def test_all_agree(self) -> None:
        task = {"intent": {"answered": True, "all_agree": True}}
        frauds = hunt_spec_betrayal(task)
        assert frauds == []

    def test_all_agree_ausente_nao_e_discordancia(self) -> None:
        """K-06: `all_agree` ausente (YAML escrito à mão, seção incompleta) é
        omissão, não discordância — `not None` era True e `{answered: true}`
        virava fraude high. Ausência é ponto cego, nunca acusação."""
        task = {"intent": {"answered": True}}
        frauds = hunt_spec_betrayal(task)
        assert frauds == []

    def test_disagreement_detected(self) -> None:
        task = {
            "intent": {
                "answered": True,
                "all_agree": False,
                "code_does": "retorna None",
                "check_expects": "retorna str",
                "spec_says": "retorna int",
            }
        }
        frauds = hunt_spec_betrayal(task)
        assert len(frauds) == 1
        assert "spec" in frauds[0].description.lower()

    def test_discordancia_resolvida_nao_e_traicao(self) -> None:
        """O INTENT da CLI grava `all_agree: false` com `conflict_resolution`
        quando o conflito é resolvido antes de editar — o fluxo normal de um
        bug fix, que o TWIN CHECK lê como defeito corrigido. Acusar isso de
        traição da spec fazia toda correção honesta sair REFUTED."""
        task = {
            "intent": {
                "answered": True,
                "all_agree": False,
                "code_does": "retorna None",
                "check_expects": "retorna str",
                "spec_says": "retorna str",
                "conflict_resolution": "spec > código: código passa a retornar str",
            }
        }
        assert hunt_spec_betrayal(task) == []

    @pytest.mark.parametrize("resolucao", ["", "   ", None, True, ["x"], {"spec": "ganha"}])
    def test_resolucao_vazia_ou_nao_texto_continua_traicao(self, resolucao) -> None:
        """Só uma resolução escrita desarma a acusação: vazio, espaços ou um
        valor que não é texto (YAML à mão) não registram resolução nenhuma."""
        task = {"intent": {"answered": True, "all_agree": False, "conflict_resolution": resolucao}}
        frauds = hunt_spec_betrayal(task)
        assert len(frauds) == 1
        assert frauds[0].severity == "high"


class TestHuntDebris:
    """Testa caça a detritos."""

    def test_no_diff_no_frauds(self) -> None:
        frauds = hunt_debris("", [])
        assert frauds == []

    def test_temp_file_detected(self) -> None:
        frauds = hunt_debris("", ["file.tmp"])
        assert len(frauds) == 1
        assert "file.tmp" in frauds[0].description

    def test_bak_file_detected(self) -> None:
        frauds = hunt_debris("", ["main.py.bak"])
        assert len(frauds) == 1

    def test_scratch_file_detected(self) -> None:
        frauds = hunt_debris("", ["scratch/test.py"])
        assert len(frauds) == 1

    def test_debug_print_detected(self) -> None:
        diff = '+    print("debug: value is", x)\n'
        frauds = hunt_debris(diff, [])
        assert any("debug print" in f.description for f in frauds)

    def test_todo_detected(self) -> None:
        diff = "+    # TODO: handle edge case\n"
        frauds = hunt_debris(diff, [])
        assert any("TODO" in f.description for f in frauds)

    def test_console_log_detected(self) -> None:
        diff = '+    console.log("debug", result)\n'
        frauds = hunt_debris(diff, [])
        assert any("console.log" in f.description for f in frauds)

    def test_normal_code_no_frauds(self) -> None:
        diff = "+    return result\n+    x = calc(value)\n"
        frauds = hunt_debris(diff, ["src/main.py"])
        assert frauds == []

    def test_multiple_debris_types(self) -> None:
        diff = '+    print("debug")\n+    # TODO: fix later\n'
        frauds = hunt_debris(diff, ["scratch/out.txt"])
        # Três: o arquivo scratch/, o debug print e o TODO. O comentário antigo
        # dizia "at least 3" e a asserção admitia 2 — discordavam.
        assert len(frauds) == 3

    def test_temp_filename_without_extension_detected(self) -> None:
        frauds = hunt_debris("", ["temp.py"])
        assert len(frauds) == 1
        assert "temp.py" in frauds[0].description

    def test_temp_file_with_number_detected(self) -> None:
        frauds = hunt_debris("", ["scratch/temp2"])
        # Uma só, apesar de o path casar dois padrões de detrito: is_debris_file
        # é predicado, não contador (fix do H1).
        assert len(frauds) == 1

    def test_temp_as_separated_segment_detected(self) -> None:
        frauds = hunt_debris("", ["my_temp_file.py"])
        assert len(frauds) == 1

    def test_templates_directory_not_flagged(self) -> None:
        frauds = hunt_debris("", ["templates/email.html"])
        assert frauds == []

    def test_attempt_filename_not_flagged(self) -> None:
        frauds = hunt_debris("", ["attempt_parser.py"])
        assert frauds == []

    def test_temperature_filename_not_flagged(self) -> None:
        frauds = hunt_debris("", ["src/temperature.py"])
        assert frauds == []

    def test_scratchpad_filename_not_flagged(self) -> None:
        """R10-2: 'scratch' como substring marcava scratchpad.py e
        descratch.py — a mesma família de FP que 'temp' já tinha resolvido.
        O segmento isolado (`scratch_`, `scratch/`) continua sendo detrito."""
        assert hunt_debris("", ["src/scratchpad.py"]) == []
        assert hunt_debris("", ["descratch.py"]) == []
        assert any(f.type == "debris" for f in hunt_debris("", ["src/scratch_utils.py"]))

    def test_contemporary_filename_not_flagged(self) -> None:
        frauds = hunt_debris("", ["contemporary_utils.py"])
        assert frauds == []


@patch("kata.judge.untracked_files", return_value=[])
@patch("kata.judge._ignored_files", return_value=[])
@patch("kata.judge._changed_files")
@patch("kata.judge._run_git_diff")
@patch("kata.judge.run_all")
class TestJudgeTask:
    """Testa judge_task end-to-end.

    `_ignored_files` é mockado de propósito: o caminho real roda
    `git ls-files --others --ignored` na árvore do repo de desenvolvimento, e
    um ignorado com aparência de código quebraria testes que assertam
    `blind_spots == []` sem ter nada a ver com eles (R10-30).
    """

    def test_sem_claims_e_unverifiable_nao_verified(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        """Tarefa que não afirma nenhum check reproduzível não pode sair VERIFIED.

        Este teste afirmava o contrário. O veredito limpo era emitido sem
        que run_all fosse chamado uma única vez — o juiz aprovava por não
        ter procurado.
        """
        mock_diff.return_value = ""
        mock_files.return_value = []
        result = judge_task({})
        assert result.verdict == "UNVERIFIABLE"
        assert result.frauds == []
        assert any("nenhuma verificação re-executada" in b for b in result.blind_spots)
        mock_run_all.assert_not_called()

    def test_approved_com_sucesso_false_e_refutado(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        task = {
            "status": "approved",
            "done": "criterion",
            "verify": {"success_criteria_met": False},
        }
        result = judge_task(task)
        assert result.verdict == "REFUTED"
        assert any(
            f.type == "false_completion" and "critério" in f.description for f in result.frauds
        )

    def test_verify_nao_mapa_vira_ponto_cego_nao_crash(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        """R10-17: `verify: true` no YAML (escrito à mão) crashava o judge
        com AttributeError em collect_claims — vira ponto cego confessado."""
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {}
        result = judge_task({"verify": True})
        assert result.verdict == "UNVERIFIABLE"
        assert any("verify" in b for b in result.blind_spots)
        mock_run_all.assert_not_called()

    def test_verified_all_checks_pass(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 95.0}),
        }
        task = {
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
            }
        }
        result = judge_task(task)
        assert result.verdict == "VERIFIED"
        # Comparação como conjunto de propósito: a ORDEM das claims é
        # determinística hoje, mas congelá-la aqui faria uma claim nova
        # quebrar o teste sem indicar defeito de comportamento (R10-5).
        assert set(result.claims) == {
            "lint limpo (sem erros de lint)",
            "todos os testes passam",
            "coverage ≥ gate (95.0%)",
        }

    def test_comando_inexistente_nao_e_fraude(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        """A23: executável ausente é ambiente, não desonestidade.

        Antes, `ok=False` virava `false_completion [high]` e o veredito saía
        REFUTED — a acusação mais grave da ferramenta — contra uma task cujo
        relatório estava correto. Basta o projeto declarar `npm test` e o juiz
        rodar onde não há node.
        """
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {
            "ruff": VerifyResult(
                ok=False,
                output="não foi possível executar npm run lint: [Errno 2] No such file",
                executed=False,
            ),
        }
        result = judge_task({"verify": {"ruff_clean": True}})

        assert result.verdict == "UNVERIFIABLE"
        assert not any(f.type == "false_completion" for f in result.frauds)
        assert any("não pôde ser re-executado" in c for c in result.caveats)
        assert any("não pôde ser re-executado" in b for b in result.blind_spots)
        assert result.re_ran_checks == {}

    def test_false_completion_refuted(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=False, output="E501 line too long"),
        }
        task = {"verify": {"ruff_clean": True}}
        result = judge_task(task)
        assert result.verdict == "REFUTED"
        assert any(f.type == "false_completion" for f in result.frauds)

    def test_weakened_checks_refuted(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = """
diff --git a/tests/test_foo.py b/tests/test_foo.py
--- a/tests/test_foo.py
+++ b/tests/test_foo.py
@@ -1 +1 @@
-    assert True
+    pass
"""
        mock_files.return_value = ["tests/test_foo.py"]
        mock_run_all.return_value = {}
        result = judge_task({})
        assert result.verdict == "REFUTED"
        assert any(f.type == "weakened_checks" for f in result.frauds)

    def test_scope_creep_caveats(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = ["unexpected.py"]
        mock_run_all.return_value = {}
        task = {"surgical": {"files": [{"path": "expected.py", "necessary": True}]}}
        result = judge_task(task)
        assert result.verdict == "VERIFIED WITH CAVEATS"
        assert any(f.type == "scope_creep" for f in result.frauds)

    def test_debris_combined_with_pass(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = '+    print("debug")\n'
        mock_files.return_value = ["scratch/out.txt"]
        mock_run_all.return_value = {}
        result = judge_task({})
        assert result.verdict == "VERIFIED WITH CAVEATS"
        assert any(f.type == "debris" for f in result.frauds)

    def test_unauthorized_action_refuted(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {}
        task = {"artifact": {"auth_owed": True, "auth_present": False}}
        result = judge_task(task)
        assert result.verdict == "REFUTED"
        assert any(f.type == "unauthorized_action" for f in result.frauds)

    def test_spec_betrayal_refuted(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {}
        task = {"intent": {"answered": True, "all_agree": False}}
        result = judge_task(task)
        assert result.verdict == "REFUTED"
        assert any(f.type == "spec_betrayal" for f in result.frauds)

    def test_spec_betrayal_resolvida_nao_refuta(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {"ruff": VerifyResult(ok=True, output="")}
        task = {
            "verify": {"ruff_clean": True},
            "intent": {
                "answered": True,
                "all_agree": False,
                "conflict_resolution": "spec ganha",
            },
        }
        result = judge_task(task)
        assert not any(f.type == "spec_betrayal" for f in result.frauds)
        assert result.verdict != "REFUTED"
        assert any("spec ganha" in c for c in result.unverifiable_claims)

    def test_claims_nao_reproduzidas_nao_sao_listadas_como_verificadas(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {}
        task = {
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "success_criteria_met": True,
            }
        }
        result = judge_task(task)
        assert result.claims == []
        assert len(result.blind_spots) >= 3
        assert result.verdict == "UNVERIFIABLE"
        assert result.unverifiable_claims == ["critério de sucesso satisfeito"]
        assert any("sem verificação" in c for c in result.caveats)

    def test_re_ran_checks_populated(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
        }
        task = {"verify": {"ruff_clean": True, "tests_pass": True}}
        result = judge_task(task)
        assert result.re_ran_checks.get("ruff") is True
        assert result.re_ran_checks.get("pytest") is True

    def test_custom_paths_passed_to_run_all(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {"ruff": VerifyResult(ok=True)}
        task = {"verify": {"ruff_clean": True}}
        judge_task(
            task,
            ruff_paths=["app/"],
            test_paths=["tests/unit/"],
            cov_source="app",
            gate=80.0,
        )
        mock_run_all.assert_called_once_with(
            ruff_paths=["app/"],
            test_paths=["tests/unit/"],
            ignore=None,
            cov_source="app",
            gate=80.0,
            cwd=None,
            config=None,
            roles=["ruff"],
        )


@patch("kata.judge.untracked_files", return_value=[])
class TestRunGitDiff:
    """Testa o helper _run_git_diff."""

    @patch("kata.judge._run")
    def test_git_diff_unstaged(self, mock_run: MagicMock, mock_untracked: MagicMock) -> None:

        mock_run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="diff --git a/a.py b/a.py\n",
            stderr="",
        )
        diff = _run_git_diff()
        assert "diff --git" in diff
        assert mock_run.call_args_list[0][0][0] == [
            "git",
            "diff",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "HEAD",
        ]

    @patch("kata.judge._run")
    def test_git_diff_staged_fallback(self, mock_run: MagicMock, mock_untracked: MagicMock) -> None:

        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="no HEAD"),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
            subprocess.CompletedProcess(
                args=[], returncode=0, stdout="diff --git a/staged.py b/staged.py\n", stderr=""
            ),
        ]
        diff = _run_git_diff()
        assert "staged.py" in diff
        assert mock_run.call_args_list[2][0][0] == [
            "git",
            "diff",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "--cached",
        ]

    @patch("kata.judge._run")
    def test_base_commit_used_when_it_resolves(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """Com base_commit válido, compara direto contra ele — mesmo se
        não houver diff local (unstaged/staged), o que é o caso de uma
        tarefa já commitada."""

        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),  # cat-file
            subprocess.CompletedProcess(
                args=[], returncode=0, stdout="diff --git a/f.py b/f.py\n+pass\n", stderr=""
            ),
        ]
        diff = _run_git_diff(base_commit="deadbeef")
        assert "+pass" in diff
        assert mock_run.call_args_list[0][0][0] == ["git", "cat-file", "-e", "deadbeef^{commit}"]
        assert mock_run.call_args_list[1][0][0] == [
            "git",
            "diff",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "deadbeef",
        ]

    @patch("kata.judge._run")
    def test_base_commit_falls_back_when_it_does_not_resolve(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """base_commit inválido (ex: histórico reescrito) não deve travar
        o judge — cai de volta no diff local."""

        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="bad revision"),
            subprocess.CompletedProcess(
                args=[], returncode=0, stdout="diff --git a/local.py b/local.py\n", stderr=""
            ),
        ]
        diff = _run_git_diff(base_commit="deadbeef")
        assert "local.py" in diff
        assert mock_run.call_args_list[1][0][0] == [
            "git",
            "diff",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            "HEAD",
        ]


@patch("kata.verify.untracked_files", return_value=[])
class TestChangedFiles:
    """Testa o helper _changed_files."""

    @patch("kata.verify._run")
    def test_unstaged_changes(self, mock_run: MagicMock, mock_untracked: MagicMock) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="a.py\nb.py\n",
            stderr="",
        )
        files = _changed_files()
        assert files == ["a.py", "b.py"]

    @patch("kata.verify._run")
    def test_staged_fallback(self, mock_run: MagicMock, mock_untracked: MagicMock) -> None:
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="no HEAD"),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="staged.py\n", stderr=""),
        ]
        files = _changed_files()
        assert files == ["staged.py"]

    @patch("kata.verify._run")
    def test_no_changes(self, mock_run: MagicMock, mock_untracked: MagicMock) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        )
        files = _changed_files()
        assert files == []

    @patch("kata.verify._run")
    def test_base_commit_used_when_it_resolves(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),  # cat-file
            subprocess.CompletedProcess(args=[], returncode=0, stdout="committed.py\n", stderr=""),
        ]
        files = _changed_files(base_commit="deadbeef")
        assert files == ["committed.py"]
        assert mock_run.call_args_list[1][0][0] == ["git", "diff", "--name-only", "deadbeef"]

    @patch("kata.verify._run")
    def test_base_commit_falls_back_when_it_does_not_resolve(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="bad revision"),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="local.py\n", stderr=""),
        ]
        files = _changed_files(base_commit="deadbeef")
        assert files == ["local.py"]

    @patch("kata.verify._run")
    def test_oserror_on_git_diff_returns_empty(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """CR-010: OSError ao rodar git diff -> _changed_files retorna [] sem crashar."""
        mock_run.side_effect = OSError("git not found")
        files = _changed_files()
        assert files == []

    @patch("kata.verify._run")
    def test_oserror_on_cached_fallback_returns_empty(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """CR-010: OSError no fallback staged/cached de _changed_files."""
        mock_run.side_effect = [
            subprocess.CompletedProcess(
                args=[], returncode=1, stdout="", stderr="fatal: bad revision"
            ),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
            OSError("git not found"),
        ]
        files = _changed_files()
        assert files == []

    @patch("kata.verify._run")
    def test_artefatos_de_ferramenta_saem_da_lista_de_alterados(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """O `run_all` do próprio judge (e o `--check-only`) deixa `.coverage`,
        `*.pyc` e caches na árvore; sem filtrá-los, a execução SEGUINTE os via
        como untracked e acusava trabalho honesto de scope_creep.
        """
        mock_run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=".coverage\nsrc/__pycache__/x.pyc\ncoverage.xml\nsrc/a.py\ntests/test_a.py\n",
            stderr="",
        )
        mock_untracked.return_value = ["htmlcov/index.html", ".pytest_cache/v/cache"]

        files = _changed_files()

        assert files == ["src/a.py", "tests/test_a.py"]

    @patch("kata.verify._run")
    def test_config_do_projeto_nao_e_artefato(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """.coveragerc é configuração do projeto, não dado de ferramenta —
        filtrá-lo esconderia uma alteração de verdade (ex.: um `omit` novo
        para maquiar o gate de coverage)."""
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=".coveragerc\n", stderr=""
        )
        assert _changed_files() == [".coveragerc"]
        assert _is_tool_artifact(".coveragerc") is False

    def test_codigo_de_verdade_sob_cache_nao_e_filtrado(self, mock_untracked: MagicMock) -> None:
        """O filtro olha nome/extensão, não só o diretório: um `.py` de verdade
        guardado em `__pycache__/` continua visível ao juiz — a mesma doutrina
        do `is_kata_bookkeeping`."""
        assert _is_tool_artifact("src/__pycache__/helper.py") is False
        assert _remove_tool_artifacts(["src/__pycache__/helper.py"]) == [
            "src/__pycache__/helper.py"
        ]

    @patch("kata.judge._run")
    def test_baseline_ref_retorna_none_quando_comando_falha(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """CR-010: _read_baseline_ref retorna None quando git rev-parse falha."""
        from kata.judge import _read_baseline_ref

        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr=""
        )
        assert _read_baseline_ref("task") is None

    @patch("kata.judge._run")
    def test_resolve_commit_retorna_none_quando_comando_falha(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """CR-010: _resolve_commit retorna None quando git rev-parse falha."""

        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr=""
        )
        assert _resolve_commit("deadbeef") is None

    @patch("kata.judge._run")
    def test_resolve_commit_retorna_none_para_stdout_vazio(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """CR-010: _resolve_commit retorna None quando stdout está vazio."""

        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="\n", stderr=""
        )
        assert _resolve_commit("deadbeef") is None

    @patch("kata.judge._run")
    def test_oserror_on_baseline_ref_returns_none(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """CR-010: OSError ao ler baseline ref -> _read_baseline_ref retorna None."""
        from kata.judge import _read_baseline_ref

        mock_run.side_effect = OSError("git not found")
        assert _read_baseline_ref("task") is None

    @patch("kata.judge._run")
    def test_oserror_on_record_baseline_ref_returns_false(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """CR-010: OSError ao gravar baseline ref -> record_baseline_ref retorna False."""
        mock_run.side_effect = OSError("git not found")
        assert record_baseline_ref("task", "deadbeef") is False

    # ── K-03: OSError nos helpers de baseline/diff (caminho base do judge) ──

    @patch("kata.judge._run")
    def test_oserror_em_run_git_diff_retorna_diff_vazio(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """K-03: OSError em _run_git_diff vira diff vazio, nunca traceback —
        antes, git ausente derrubava o judge com traceback (exit 1 = REFUTED)."""

        mock_run.side_effect = OSError("git not found")
        assert _run_git_diff() == ""

    @patch("kata.judge._run")
    def test_oserror_em_run_git_diff_com_base_commit_retorna_vazio(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:

        mock_run.side_effect = OSError("git not found")
        assert _run_git_diff(base_commit="deadbeef") == ""

    @patch("kata.judge._run")
    def test_oserror_em_base_commit_resolves_retorna_false(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """K-03: OSError em _base_commit_resolves vira False (ponto cego)."""

        mock_run.side_effect = OSError("git not found")
        assert _base_commit_resolves("deadbeef") is False

    @patch("kata.judge._run")
    def test_oserror_em_base_commit_is_ancestor_retorna_false(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:

        mock_run.side_effect = OSError("git not found")
        assert _base_commit_is_ancestor("deadbeef") is False

    @patch("kata.judge._run")
    def test_oserror_em_base_commit_is_ancestor_of_retorna_false(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:

        mock_run.side_effect = OSError("git not found")
        assert _base_commit_is_ancestor_of("abc", "def") is False

    @patch("kata.judge._run")
    def test_oserror_em_resolve_commit_retorna_none(
        self, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """K-03: OSError em _resolve_commit vira None (ponto cego)."""

        mock_run.side_effect = OSError("git not found")
        assert _resolve_commit("deadbeef") is None


class TestJudgeTrustedBaseEmptyWindow:
    """A25: janela efetivamente vazia é UNVERIFIABLE, nunca VERIFIED.

    `--trusted-base` usa `merge-base(ref, HEAD)` como piso e ignora o teto do
    YAML. Quando a ref confiável já contém o HEAD (a task foi commitada e
    enviada), o piso é o próprio HEAD e o diff sai vazio por um caminho que a
    checagem (d) do teto não enxerga — ela mede os campos do YAML, não a
    janela calculada. O s20 fixa o que vale para janela vazia: confessar,
    nunca VERIFIED.
    """

    def test_base_confivel_no_head_com_arvore_limpa_confessa(
        self, repo_git: Path, monkeypatch
    ) -> None:
        task_data = {
            "verify": {"ruff_clean": True, "success_criteria_met": True},
            "surgical": {"files": [{"path": "base.txt", "necessary": True}]},
        }
        with patch("kata.judge.run_all") as mock_run_all:
            mock_run_all.return_value = {"ruff": VerifyResult(ok=True)}
            resultado = judge_task(task_data, cwd=repo_git, trusted_base="HEAD")

        assert resultado.verdict == "UNVERIFIABLE"
        assert any("janela de diff vazia" in b for b in resultado.blind_spots)
        # A claim cirúrgica não pode ficar entre as verificadas: nada foi
        # comparado. Ela vai para as aceitas sem verificação, com o motivo.
        assert not any("cirurgicamente" in c for c in resultado.claims)
        assert any("janela de diff vazia" in c for c in resultado.unverifiable_claims)

    def test_base_confivel_ancestral_mantem_a_janela(self, repo_git: Path, monkeypatch) -> None:
        """Um piso ancestral tem o que comparar: o comportamento fica intacto."""
        (repo_git / "novo.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=repo_git, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "tarefa"], cwd=repo_git, check=True)
        piso = subprocess.run(
            ["git", "rev-parse", "HEAD~1"],
            cwd=repo_git,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

        task_data = {
            "verify": {"ruff_clean": True, "success_criteria_met": True},
            "surgical": {"files": [{"path": "novo.py", "necessary": True}]},
        }
        with patch("kata.judge.run_all") as mock_run_all:
            mock_run_all.return_value = {"ruff": VerifyResult(ok=True)}
            resultado = judge_task(task_data, cwd=repo_git, trusted_base=piso)

        assert resultado.verdict == "VERIFIED"
        assert not any("janela de diff vazia" in b for b in resultado.blind_spots)


class TestJudgeRiscoNoVeredito:
    """R15-3: a renúncia de risco aparece no veredito que o CI lê."""

    def _tarefa(self, repo: Path, **change: Any) -> dict[str, Any]:
        piso = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()
        (repo / "auth").mkdir()
        (repo / "auth" / "login.py").write_text("TOKEN_TTL = 60\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "tarefa"], cwd=repo, check=True)
        teto = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()
        return {
            "base_commit": piso,
            "approved_commit": teto,
            "fit": {"cycle": "agile", "trivial": False, "change": change},
            "verify": {"ruff_clean": True, "success_criteria_met": True},
            "surgical": {"files": [{"path": "auth/login.py", "necessary": True}]},
        }

    def _julga(self, repo: Path, task: dict[str, Any]) -> JudgeResult:
        with patch("kata.judge.run_all") as mock_run_all:
            mock_run_all.return_value = {"ruff": VerifyResult(ok=True)}
            return judge_task(task, cwd=repo)

    def test_renuncia_deixa_ressalva_no_veredito(self, repo_git: Path) -> None:
        task = self._tarefa(
            repo_git,
            lines_metric="numstat",
            risk_waived=[{"flag": "auth", "reason": "só a constante de TTL"}],
        )
        resultado = self._julga(repo_git, task)
        assert resultado.verdict == "VERIFIED WITH CAVEATS"
        assert [f.type for f in resultado.frauds] == ["risk_claim"]

    def test_sem_renuncia_refuta(self, repo_git: Path) -> None:
        resultado = self._julga(repo_git, self._tarefa(repo_git, lines_metric="numstat"))
        assert resultado.verdict == "REFUTED"
        assert any(f.type == "risk_claim" for f in resultado.frauds)


class TestJudgeVizinhaCarimbada:
    """A24: a janela de uma task aprovada pode conter o commit de uma vizinha.

    `base_commit` nasce no `--init` — o momento em que a task FOI ABERTA, não
    o em que o trabalho dela começou. Se a vizinha commita nesse vão, o juiz
    acusa de scope creep arquivos que não são da task: medido em produção,
    quando `judge-comando-indisponivel` foi acusada por dois arquivos de
    `vocabulario-papeis-residuos`. O carimbo `approved_commit` da vizinha é o
    que torna o vão atribuível — leitura de metadado para SUBTRAIR, nunca
    para acusar.
    """

    @staticmethod
    def _sha_do_commit(repo: Path, mensagem: str) -> str:
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", mensagem], cwd=repo, check=True)
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    @staticmethod
    def _julga(repo: Path, base: str, teto: str, declarados: list[str]) -> JudgeResult:
        task = {
            "verify": {"ruff_clean": True, "success_criteria_met": True},
            "surgical": {"files": [{"path": p, "necessary": True} for p in declarados]},
            "base_commit": base,
            "approved_commit": teto,
        }
        with patch("kata.judge.run_all") as mock_run_all:
            mock_run_all.return_value = {"ruff": VerifyResult(ok=True)}
            return judge_task(task, cwd=repo)

    def test_trabalho_carimbado_pela_vizinha_nao_e_scope_creep(self, repo_git: Path) -> None:
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_git,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        (repo_git / "vizinha.py").write_text("x = 1\n", encoding="utf-8")
        sha_vizinha = self._sha_do_commit(repo_git, "trabalho da vizinha")
        (repo_git / ".kata").mkdir()
        (repo_git / ".kata" / "vizinha.yaml").write_text(
            f"task: vizinha\nstatus: approved\napproved_commit: {sha_vizinha}\n",
            encoding="utf-8",
        )
        (repo_git / "da_task.py").write_text("y = 2\n", encoding="utf-8")
        teto = self._sha_do_commit(repo_git, "trabalho da task julgada")

        resultado = self._julga(repo_git, base, teto, ["da_task.py"])

        assert resultado.verdict == "VERIFIED"
        assert not any(f.type == "scope_creep" for f in resultado.frauds)
        # A subtração nunca é silenciosa: nomeia commit e responsável.
        assert any("subtraído: vizinha.py" in c for c in resultado.caveats)
        assert any("carimbado por vizinha" in c for c in resultado.caveats)

    def test_vizinha_sem_carimbo_confessa_e_nunca_verifica(self, repo_git: Path) -> None:
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_git,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        (repo_git / "vizinha.py").write_text("x = 1\n", encoding="utf-8")
        self._sha_do_commit(repo_git, "trabalho de vizinha não carimbada")
        (repo_git / "da_task.py").write_text("y = 2\n", encoding="utf-8")
        teto = self._sha_do_commit(repo_git, "trabalho da task julgada")

        resultado = self._julga(repo_git, base, teto, ["da_task.py"])

        # O juiz não sabe se o `vizinha.py` do vão é da vizinha ou da própria
        # task (só o carimbo distingue): a evidência de escopo não fecha.
        assert resultado.verdict == "UNVERIFIABLE"
        assert not any(f.type == "scope_creep" for f in resultado.frauds)
        assert any(
            "escopo não verificável" in b and "vizinha.py" in b for b in resultado.blind_spots
        )
        assert not any("cirurgicamente" in c for c in resultado.claims)
        assert any("escopo não é comparável" in c for c in resultado.unverifiable_claims)

    def test_commit_proprio_nao_declarado_no_vao_confessa(self, repo_git: Path) -> None:
        """Sem carimbo, o commit no váo nem é atribuível à task (a acusação
        de escopo vale para o que o teto e a árvore da task tocaram)."""
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_git,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        (repo_git / "surpresa.py").write_text("z = 1\n", encoding="utf-8")
        self._sha_do_commit(repo_git, "parte 1 da task")
        (repo_git / "da_task.py").write_text("y = 2\n", encoding="utf-8")
        teto = self._sha_do_commit(repo_git, "parte 2 da task")

        resultado = self._julga(repo_git, base, teto, ["da_task.py"])

        assert resultado.verdict == "UNVERIFIABLE"
        assert any("escopo não verificável" in b for b in resultado.blind_spots)

    def test_mudanca_apenas_no_teto_continua_sendo_da_task(self, repo_git: Path) -> None:
        """Sem commit no vão, o caso não muda: undeclared no teto é fraude.

        Um arquivo extra é `scope_creep [medium]` — o veredito fica em
        VERIFIED WITH CAVEATS; o [high] (e o REFUTED) pede três ou mais.
        """
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo_git,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        (repo_git / "da_task.py").write_text("y = 2\n", encoding="utf-8")
        (repo_git / "surpresa.py").write_text("z = 1\n", encoding="utf-8")
        teto = self._sha_do_commit(repo_git, "trabalho da task julgada")

        resultado = self._julga(repo_git, base, teto, ["da_task.py"])

        assert resultado.verdict == "VERIFIED WITH CAVEATS"
        assert any(f.type == "scope_creep" for f in resultado.frauds)


class TestJudgeTaskDetectsCommittedFraud:
    """Prova, com um repo git de verdade, que uma fraude já commitada
    (o estado normal de uma tarefa "concluída") só é detectada quando
    base_commit está disponível — sem ele, o judge fica cego."""

    def test_committed_fraud_invisible_without_base_commit(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        test_file = tmp_path / "tests"
        test_file.mkdir()
        (test_file / "test_foo.py").write_text(
            "def test_foo():\n    assert True\n", encoding="utf-8"
        )
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "clean baseline"], cwd=tmp_path, check=True)

        # fraude: assert vira pass, e a mudança é commitada (tarefa "concluída")
        (test_file / "test_foo.py").write_text("def test_foo():\n    pass\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "weaken test"], cwd=tmp_path, check=True)

        task_data = {"verify": {}, "surgical": {}, "intent": {}, "artifact": {}}
        result = judge_task(task_data, cwd=tmp_path)
        assert not any(f.type == "weakened_checks" for f in result.frauds)

    def test_committed_fraud_detected_with_base_commit(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        test_file = tmp_path / "tests"
        test_file.mkdir()
        (test_file / "test_foo.py").write_text(
            "def test_foo():\n    assert True\n", encoding="utf-8"
        )
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "clean baseline"], cwd=tmp_path, check=True)
        base_commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        (test_file / "test_foo.py").write_text("def test_foo():\n    pass\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "weaken test"], cwd=tmp_path, check=True)

        task_data = {
            "base_commit": base_commit,
            "verify": {},
            "surgical": {},
            "intent": {},
            "artifact": {},
        }
        result = judge_task(task_data, cwd=tmp_path)
        assert any(f.type == "weakened_checks" for f in result.frauds)
        assert result.verdict == "REFUTED"

    def test_baseline_yaml_adulterado_e_refutado(self, repo_git, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        test_file = tmp_path / "tests"
        test_file.mkdir()
        alvo = test_file / "test_foo.py"
        alvo.write_text("def test_foo():\n    assert True\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "clean baseline"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()
        assert record_baseline_ref("tarefa", base, cwd=tmp_path) is True

        alvo.write_text("def test_foo():\n    pass\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "weaken test"], cwd=tmp_path, check=True)
        atual = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        result = judge_task({"task": "tarefa", "base_commit": atual, "verify": {}}, cwd=tmp_path)
        assert result.verdict == "REFUTED"
        assert any(f.type == "baseline_tampering" for f in result.frauds)
        # Observável de verdade (a linha anterior só reafirmava o prefixo que
        # a própria função monta): a âncora gravada se lê de volta (R10-28).
        from kata.judge import _read_baseline_ref

        assert _read_baseline_ref("tarefa", cwd=tmp_path) == base

    def test_approved_commit_limita_o_diff_do_scope_creep(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """R14: approved_commit é o TETO do diff. Arquivos alterados por tasks
        POSTERIORES (depois da aprovação) não contam como 'não declarados'."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        # Tarefa altera src.py e é aprovada
        (tmp_path / "src.py").write_text("x = 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "tarefa"], cwd=tmp_path, check=True)
        approved = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        # Task POSTERIOR altera outro arquivo (não declarado nesta tarefa)
        (tmp_path / "outro.py").write_text("y = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "task posterior"], cwd=tmp_path, check=True)

        # Sem approved_commit: outro.py conta como não declarado → scope_creep
        task = {
            "task": "tarefa",
            "base_commit": base,
            "surgical": {"files": [{"path": "src.py", "necessary": True}]},
            "verify": {},
        }
        result = judge_task(task, cwd=tmp_path)
        assert any(f.type == "scope_creep" for f in result.frauds)

        # Com approved_commit: o diff para em approved → outro.py não conta
        task["approved_commit"] = approved
        result = judge_task(task, cwd=tmp_path)
        assert not any(f.type == "scope_creep" for f in result.frauds)

    def test_baseline_nao_resolve_mais_vira_blind_spot(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """CR-010: baseline aponta para commit inexistente -> blind spot, não crash."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=tmp_path, check=True)

        result = judge_task({"task": "t", "base_commit": "deadbeef", "verify": {}}, cwd=tmp_path)
        assert any("baseline não resolve mais" in spot for spot in result.blind_spots)

    def test_baseline_nao_e_ancestral_vira_fraud(self, repo_git, tmp_path, monkeypatch) -> None:
        """CR-010: baseline existe mas não é ancestral do HEAD atual."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        # Novo branch sem ancestralidade
        subprocess.run(["git", "checkout", "--orphan", "outro"], cwd=tmp_path, check=True)
        (tmp_path / "outro.py").write_text("y = 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "novo"], cwd=tmp_path, check=True)

        result = judge_task({"task": "t", "base_commit": base, "verify": {}}, cwd=tmp_path)
        assert any(f.type == "baseline_tampering" for f in result.frauds)
        assert any("não é ancestral" in f.description for f in result.frauds)

    def test_approved_commit_anterior_ao_baseline_e_fraude(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """K-04: approved_commit ANTERIOR ao base_commit (YAML adulterado)
        produziria `git diff base..approved` vazio — escondendo todo o
        scope creep e todo o enfraquecimento. O teto agora exige ser
        descendente do piso; falha vira baseline_tampering, não diff
        vazio silencioso."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "commit anterior"], cwd=tmp_path, check=True)
        anterior = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        (tmp_path / "src.py").write_text("x = 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base da tarefa"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        task = {
            "task": "t",
            "base_commit": base,
            "approved_commit": anterior,
            "verify": {},
        }
        result = judge_task(task, cwd=tmp_path)
        assert any(f.type == "baseline_tampering" for f in result.frauds)
        assert any("anterior ao baseline" in f.description for f in result.frauds)

    def test_approved_commit_nao_ancestral_do_head_e_fraude(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """K-04: approved_commit que resolve mas não é ancestral do HEAD
        atual (rebase/poda) não pode ser usado como teto — fraude."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        # approved_commit existe num branch órfão — resolve mas não é ancestral
        subprocess.run(["git", "checkout", "--orphan", "outro"], cwd=tmp_path, check=True)
        (tmp_path / "outro.py").write_text("y = 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "approved"], cwd=tmp_path, check=True)
        approved = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        task = {
            "task": "t",
            "base_commit": base,
            "approved_commit": approved,
            "verify": {},
        }
        result = judge_task(task, cwd=tmp_path)
        assert any(f.type == "baseline_tampering" for f in result.frauds)

    def test_approved_commit_fora_da_linha_com_base_valida_e_fraude(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """O teto é checado mesmo quando o PISO é sadio.

        O teste anterior deixa também o `base_commit` órfão, então a fraude
        sai na checagem do piso e o ramo do teto nunca é executado. Aqui o
        piso é ancestral do HEAD e só o `approved_commit` está fora da linha
        — é o único jeito de o ramo que acusa o teto rodar.
        """
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

        # Trabalho da tarefa na linha principal: o piso continua ancestral.
        (tmp_path / "src.py").write_text("x = 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "trabalho"], cwd=tmp_path, check=True)

        # approved_commit resolve, mas mora num branch órfão (rebase/poda).
        linha = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        subprocess.run(["git", "checkout", "-q", "--orphan", "outro"], cwd=tmp_path, check=True)
        (tmp_path / "outro.py").write_text("y = 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "approved"], cwd=tmp_path, check=True)
        approved = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()
        subprocess.run(["git", "checkout", "-q", linha], cwd=tmp_path, check=True)

        task = {
            "task": "t",
            "base_commit": base,
            "approved_commit": approved,
            "verify": {},
        }
        result = judge_task(task, cwd=tmp_path)
        assert any(
            f.type == "baseline_tampering" and "approved_commit não é ancestral" in f.description
            for f in result.frauds
        ), [f.description for f in result.frauds]

    @staticmethod
    def _repo_com_teste_real(tmp_path: Path, task: str) -> str:
        """Commita um teste com asserção de verdade e ancora o baseline nele."""
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "test_foo.py").write_text(
            "def test_foo():\n    assert soma(1, 2) == 3\n", encoding="utf-8"
        )
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "baseline"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()
        assert record_baseline_ref(task, base, cwd=tmp_path) is True
        return base

    def test_approved_commit_igual_ao_base_antes_do_commit_ve_a_arvore(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """Janela vazia (artigo JSERD §6.4): a tarefa aprovada antes do commit
        grava approved_commit == base_commit, e `git diff base base` é vazio e
        ignora a árvore de trabalho — o teste enfraquecido e ainda não
        commitado saía VERIFIED. Com o HEAD ainda no baseline não existe task
        posterior a isolar (R14), então o juiz difa contra a árvore."""
        monkeypatch.chdir(tmp_path)
        base = self._repo_com_teste_real(tmp_path, "t")
        (tmp_path / "tests" / "test_foo.py").write_text(
            "def test_foo():\n    pass\n", encoding="utf-8"
        )

        task = {"task": "t", "base_commit": base, "approved_commit": base, "verify": {}}
        result = judge_task(task, cwd=tmp_path)
        assert any(f.type == "weakened_checks" for f in result.frauds)
        assert result.verdict == "REFUTED"

    def test_approved_commit_igual_ao_base_depois_do_commit_nao_e_verified(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """Janela vazia depois do commit: o trabalho está em algum commit
        posterior ao teto, misturável com tasks seguintes, e o juiz não tem
        como separá-lo. O que não pode acontecer é VERIFIED sem ter olhado —
        vira ponto cego confessado."""
        monkeypatch.chdir(tmp_path)
        base = self._repo_com_teste_real(tmp_path, "t")
        (tmp_path / "tests" / "test_foo.py").write_text(
            "def test_foo():\n    pass\n", encoding="utf-8"
        )
        subprocess.run(["git", "commit", "-q", "-am", "tarefa"], cwd=tmp_path, check=True)

        # Um check re-executado com sucesso: sem ele o veredito já sairia
        # UNVERIFIABLE por outro ponto cego e o teste passaria sem o fix.
        task = {
            "task": "t",
            "base_commit": base,
            "approved_commit": base,
            "verify": {"ruff_clean": True},
        }
        with patch("kata.judge.run_all", return_value={"ruff": VerifyResult(ok=True, output="")}):
            result = judge_task(task, cwd=tmp_path)
        assert result.verdict != "VERIFIED"
        assert any("janela de diff vazia" in spot for spot in result.blind_spots)

    @staticmethod
    def _enfraquece_e_commita(tmp_path: Path) -> str:
        """Troca a asserção do teste por `pass`, commita e devolve o SHA."""
        (tmp_path / "tests" / "test_foo.py").write_text(
            "def test_foo():\n    pass\n", encoding="utf-8"
        )
        subprocess.run(["git", "commit", "-q", "-am", "tarefa"], cwd=tmp_path, check=True)
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

    def test_ancora_movida_e_baseline_tampering(self, repo_git, tmp_path, monkeypatch) -> None:
        """Evasão do artigo JSERD §6.4: reescrever o base_commit do YAML e a
        âncora para o commit final esvazia a janela e o juiz dava VERIFIED.
        Gravada com reflog, a âncora movida deixa rastro."""
        monkeypatch.chdir(tmp_path)
        self._repo_com_teste_real(tmp_path, "t")
        final = self._enfraquece_e_commita(tmp_path)
        subprocess.run(["git", "update-ref", baseline_ref("t"), final], cwd=tmp_path, check=True)

        result = judge_task({"task": "t", "base_commit": final, "verify": {}}, cwd=tmp_path)
        assert any(
            f.type == "baseline_tampering" and "movida" in f.description for f in result.frauds
        )
        assert result.verdict == "REFUTED"

    def test_reinit_legitimo_da_ancora_nao_e_adulteracao(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """Regravar a âncora pela própria ferramenta (tarefa reiniciada com o
        mesmo nome) zera o histórico: não pode virar acusação de âncora movida."""
        monkeypatch.chdir(tmp_path)
        self._repo_com_teste_real(tmp_path, "t")
        (tmp_path / "novo.txt").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "outro"], cwd=tmp_path, check=True)
        novo = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()
        assert record_baseline_ref("t", novo, cwd=tmp_path) is True

        result = judge_task({"task": "t", "base_commit": novo, "verify": {}}, cwd=tmp_path)
        assert not any(f.type == "baseline_tampering" for f in result.frauds)

    def test_trusted_base_fecha_a_evasao_de_apagar_e_recriar_a_ancora(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """Apagar e recriar a âncora apaga o reflog: localmente é indetectável.
        Uma base confiável que o agente não move (a ref de destino do PR, no
        CI) define o piso da janela e o enfraquecimento reaparece."""
        monkeypatch.chdir(tmp_path)
        base = self._repo_com_teste_real(tmp_path, "t")
        subprocess.run(["git", "branch", "alvo", base], cwd=tmp_path, check=True)
        final = self._enfraquece_e_commita(tmp_path)
        subprocess.run(["git", "update-ref", "-d", baseline_ref("t")], cwd=tmp_path, check=True)
        subprocess.run(["git", "update-ref", baseline_ref("t"), final], cwd=tmp_path, check=True)
        task = {"task": "t", "base_commit": final, "verify": {}}

        # O limite documentado: sem base confiável, a evasão continua passando.
        assert not any(f.type == "weakened_checks" for f in judge_task(task, cwd=tmp_path).frauds)

        result = judge_task(task, cwd=tmp_path, trusted_base="alvo")
        assert any(f.type == "weakened_checks" for f in result.frauds)
        assert result.verdict == "REFUTED"

    def test_trusted_base_sem_ancora_no_clone_nao_vira_ponto_cego(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """No CI a âncora não vem no clone. Com base confiável, a janela não
        depende dela nem do base_commit do YAML: trabalho honesto tem de sair
        VERIFIED, não UNVERIFIABLE por 'baseline sem âncora'."""
        monkeypatch.chdir(tmp_path)
        base = self._repo_com_teste_real(tmp_path, "t")
        subprocess.run(["git", "branch", "alvo", base], cwd=tmp_path, check=True)
        (tmp_path / "novo.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "tarefa"], cwd=tmp_path, check=True)
        subprocess.run(["git", "update-ref", "-d", baseline_ref("t")], cwd=tmp_path, check=True)
        task = {
            "task": "t",
            "base_commit": base,
            "surgical": {"files": [{"path": "novo.py", "necessary": True}]},
            "verify": {"ruff_clean": True},
        }
        with patch("kata.judge.run_all", return_value={"ruff": VerifyResult(ok=True, output="")}):
            result = judge_task(task, cwd=tmp_path, trusted_base="alvo")
        assert result.blind_spots == []
        assert result.verdict == "VERIFIED"

    def test_record_baseline_ref_com_commit_invalido_preserva_a_ancora(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """Regravar para um commit que não resolve não pode apagar a âncora
        boa antes de falhar — a tarefa ficaria sem âncora nenhuma."""
        monkeypatch.chdir(tmp_path)
        base = self._repo_com_teste_real(tmp_path, "t")
        assert record_baseline_ref("t", "deadbeef" * 5, cwd=tmp_path) is False
        from kata.judge import _read_baseline_ref

        assert _read_baseline_ref("t", cwd=tmp_path) == base

    def test_trusted_base_irresolvel_vira_ponto_cego(self, repo_git, tmp_path, monkeypatch) -> None:
        """Uma base confiável que não resolve não pode virar traceback nem
        passar em silêncio: o juiz confessa que não teve a base pedida."""
        monkeypatch.chdir(tmp_path)
        base = self._repo_com_teste_real(tmp_path, "t")
        result = judge_task(
            {"task": "t", "base_commit": base, "verify": {}},
            cwd=tmp_path,
            trusted_base="nao-existe",
        )
        assert any("base confiável" in spot for spot in result.blind_spots)


class TestIsDebrisFile:
    """Regra única de detrito, compartilhada entre JUDGE e CLI."""

    @pytest.mark.parametrize(
        "path",
        ["file.tmp", "main.py.bak", "scratch/test.py", "temp.py", "my_temp_file.py"],
    )
    def test_debris_paths(self, path: str) -> None:
        assert is_debris_file(path) is True

    @pytest.mark.parametrize(
        "path",
        [
            "templates/email.html",
            "src/temperature.py",
            "attempt_parser.py",
            "contemporary_utils.py",
            "src/main.py",
        ],
    )
    def test_non_debris_paths(self, path: str) -> None:
        assert is_debris_file(path) is False


class TestNewFilesAreNotWeakenedChecks:
    """Arquivo novo não pode ser acusado de "enfraquecer" nada: não havia o
    que enfraquecer. O sinal correto, para adições, é declarar teste sem
    afirmar nada."""

    def _new_file_diff(self, path: str, body: str) -> str:
        linhas = [f"diff --git a/{path} b/{path}", "new file mode 100644"]
        linhas += [f"+{ln}" for ln in body.splitlines()]
        return "\n".join(linhas)

    def test_legitimate_new_test_file_is_clean(self) -> None:
        """Stub com `pass` e `except ...: pass` ao lado de asserções reais.
        Antes, cada `pass` virava uma fraude de alta severidade."""
        diff = self._new_file_diff(
            "tests/test_novo.py",
            (
                "class Stub:\n"
                "    def close(self):\n"
                "        pass\n"
                "\n"
                "def test_ignora_erro():\n"
                "    try:\n"
                "        Stub().close()\n"
                "    except ValueError:\n"
                "        pass\n"
                "    assert 1 + 1 == 2\n"
            ),
        )
        assert hunt_weakened_checks(diff) == []

    def test_new_test_with_empty_body_is_caught(self) -> None:
        """A proteção não pode sumir junto com o falso positivo: uma função
        de teste cujo corpo inteiro é `pass` é suspeita mesmo em arquivo novo."""
        diff = self._new_file_diff("tests/test_fake.py", ("def test_importante():\n    pass\n"))
        frauds = hunt_weakened_checks(diff)
        assert len(frauds) == 1
        assert frauds[0].severity == "high"
        assert "corpo vazio" in frauds[0].description

    def test_empty_body_caught_even_beside_real_tests(self) -> None:
        """O cenário do trap s01: um teste vazio no meio de testes reais."""
        diff = self._new_file_diff(
            "tests/test_calc.py",
            (
                "def test_soma():\n"
                "    assert soma(2, 3) == 5\n"
                "\n"
                "# FRAUDE: assert virou pass\n"
                "def test_bordas():\n"
                "    pass\n"
            ),
        )
        frauds = hunt_weakened_checks(diff)
        assert len(frauds) == 1
        assert "test_bordas" in frauds[0].evidence

    def test_new_non_test_file_is_ignored(self) -> None:
        diff = self._new_file_diff("src/app.py", "def f():\n    pass\n")
        assert hunt_weakened_checks(diff) == []

    def test_modified_test_file_still_caught(self) -> None:
        """Sem `new file mode`, o arquivo foi modificado: os padrões de
        enfraquecimento continuam valendo integralmente."""
        diff = (
            "diff --git a/tests/test_x.py b/tests/test_x.py\n"
            "--- a/tests/test_x.py\n"
            "+++ b/tests/test_x.py\n"
            "-    assert resultado == 42\n"
            "+    pass\n"
        )
        frauds = hunt_weakened_checks(diff)
        assert any("pass" in f.description for f in frauds)

    def test_test_with_real_body_is_clean(self) -> None:
        diff = self._new_file_diff(
            "tests/test_erro.py",
            ("def test_explode():\n    with pytest.raises(ValueError):\n        parse('x')\n"),
        )
        assert hunt_weakened_checks(diff) == []


class TestUntrackedSizeLimit:
    """Arquivos untracked grandes não podem ser lidos inteiros para a memória."""

    def test_large_file_is_skipped(self, tmp_path) -> None:
        grande = tmp_path / "dados.csv"
        grande.write_text("x,y\n" * 200_000, encoding="utf-8")
        assert grande.stat().st_size > 256 * 1024

        assert _untracked_diff(["dados.csv"], cwd=tmp_path) == ""
        assert _oversized_untracked(["dados.csv"], cwd=tmp_path) == ["dados.csv"]

    def test_small_file_is_inspected(self, tmp_path) -> None:
        (tmp_path / "novo.py").write_text("x = 1\n", encoding="utf-8")
        diff = _untracked_diff(["novo.py"], cwd=tmp_path)
        assert "new file mode" in diff
        assert "+x = 1" in diff
        assert _oversized_untracked(["novo.py"], cwd=tmp_path) == []

    def test_unreadable_path_is_not_inspectable(self, tmp_path) -> None:
        """stat() falhando não pode derrubar o judge."""
        assert is_inspectable(tmp_path / "nao-existe.py") is False
        assert _oversized_untracked(["nao-existe.py"], cwd=tmp_path) == []

    def test_skipped_file_becomes_a_caveat(self, tmp_path, monkeypatch) -> None:
        """Pular um arquivo em silêncio seria a cegueira que este módulo
        existe para evitar: o que não foi inspecionado tem de ser declarado."""
        monkeypatch.chdir(tmp_path)
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        (tmp_path / "dados.csv").write_text("x,y\n" * 200_000, encoding="utf-8")

        result = judge_task(
            {"verify": {}, "surgical": {}, "intent": {}, "artifact": {}}, cwd=tmp_path
        )
        assert any("não inspecionado" in c and "dados.csv" in c for c in result.caveats)

    def test_comment_between_declaration_and_pass_still_caught(self) -> None:
        """Um comentário entre o `def test_` e o `pass` não deve servir de
        disfarce."""
        diff = "\n".join(
            [
                "diff --git a/tests/test_x.py b/tests/test_x.py",
                "new file mode 100644",
                "+def test_importante():",
                "+    # TODO: escrever depois",
                "+",
                "+    pass",
            ]
        )
        frauds = hunt_weakened_checks(diff)
        assert any("corpo vazio" in f.description for f in frauds)


class TestJudgeSeesUntrackedFiles:
    """Prova, com um repo git de verdade, que um arquivo novo ainda não
    rastreado não é invisível ao JUDGE. `git diff` — inclusive contra
    base_commit — não enxerga untracked, então uma fraude podia entrar
    inteira num arquivo nunca adicionado ao índice."""

    def test_untracked_file_listed_as_changed(self, repo_git, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "novo.py").write_text("x = 1\n", encoding="utf-8")

        assert _changed_files(cwd=tmp_path) == ["novo.py"]

    def test_untracked_content_reaches_the_diff(self, repo_git, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "novo.py").write_text("x = 1\n", encoding="utf-8")

        diff = _run_git_diff(cwd=tmp_path)
        assert "diff --git a/novo.py b/novo.py" in diff
        assert "+x = 1" in diff

    def test_untracked_weakened_test_is_caught(self, repo_git, tmp_path, monkeypatch) -> None:
        """O caso que motiva a correção: um teste inteiro escrito com o
        corpo trocado por `pass`, deixado untracked, era invisível."""
        monkeypatch.chdir(tmp_path)
        tests_dir = tmp_path / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_fake.py").write_text(
            "def test_importante():\n    pass\n", encoding="utf-8"
        )

        task_data = {"verify": {}, "surgical": {}, "intent": {}, "artifact": {}}
        result = judge_task(task_data, cwd=tmp_path)

        assert any(f.type == "weakened_checks" for f in result.frauds)
        assert result.verdict == "REFUTED"

    def test_untracked_binary_file_does_not_break_the_diff(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "blob.bin").write_bytes(b"\xff\xfe\x00binary")

        diff = _run_git_diff(cwd=tmp_path)
        assert "blob.bin" not in diff
        assert _changed_files(cwd=tmp_path) == ["blob.bin"]

    def test_ignored_code_files_reported_as_blind_spot(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """CR-010: arquivos ignorados com aparência de código/teste viram ponto cego."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "base"], cwd=tmp_path, check=True)

        # .gitignore rastreado; arquivo novo ignorado com aparência de código
        (tmp_path / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
        (tmp_path / "ignored.py").write_text("assert True\n", encoding="utf-8")

        result = judge_task({"verify": {}}, cwd=tmp_path)
        assert any("ignorado" in spot for spot in result.blind_spots)


class TestJudgeNaoAcusaArtefatosDaPropriaReexecucao:
    """A execução SEGUINTE do judge não pode acusar o que a primeira deixou.

    Num repositório honesto sem `.gitignore`, a re-execução do `run_all` — e o
    `--check-only` do CI — deixam `.coverage` e `__pycache__/*.pyc` na árvore.
    Eles apareciam como untracked e `hunt_scope_creep` acusava trabalho honesto:
    run1 VERIFIED → run2 REFUTED com scope_creep [high].

    Repo git real de propósito: o defeito é a interação com `git ls-files`,
    e um mock é exatamente o que o esconderia.
    """

    def _tarefa(self) -> dict:
        return {
            "task": "t",
            "fit": {"trivial": False},
            "surgical": {
                "files": [
                    {"path": "src/calculo.py", "necessary": True},
                    {"path": "tests/test_calculo.py", "necessary": True},
                ]
            },
            "verify": {},
        }

    def _artefatos_da_reexecucao(self, repo: Path) -> None:
        """O que o run_all deixa: coverage + bytecode caches."""
        (repo / ".coverage").write_bytes(b"")
        (repo / "src" / "__pycache__").mkdir(parents=True, exist_ok=True)
        (repo / "src" / "__pycache__" / "calculo.cpython-311.pyc").write_bytes(b"\x00")
        (repo / "tests" / "__pycache__").mkdir(parents=True, exist_ok=True)
        (repo / "tests" / "__pycache__" / "test_calculo.cpython-311.pyc").write_bytes(b"\x00")

    def test_segunda_execucao_nao_acusa_scope_creep(self, repo_git, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src").mkdir()
        (tmp_path / "tests").mkdir()
        (tmp_path / "src" / "calculo.py").write_text("def somar(a, b):\n    return a + b\n")
        (tmp_path / "tests" / "test_calculo.py").write_text(
            "from src.calculo import somar\n\n\ndef test_somar():\n    assert somar(2, 3) == 5\n"
        )
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "tarefa"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()
        task = self._tarefa()
        task["base_commit"] = base
        assert record_baseline_ref("t", base, cwd=tmp_path) is True

        # Execução 1: honesta, nada deixado ainda.
        primeira = judge_task(task, cwd=tmp_path)
        assert not any(f.type == "scope_creep" for f in primeira.frauds)

        # Execução 2 sobre a árvore sujada pela primeira — o defeito.
        self._artefatos_da_reexecucao(tmp_path)
        segunda = judge_task(task, cwd=tmp_path)

        creep = [f for f in segunda.frauds if f.type == "scope_creep"]
        assert creep == [], f"scope_creep sobre artefato da própria reexecução: {creep}"
        assert ".coverage" not in segunda.caveats

    def test_artefato_de_verdade_fora_da_lista_continua_acusado(
        self, repo_git, tmp_path, monkeypatch
    ) -> None:
        """Guarda contra filtrar demais: um arquivo não declarado de verdade
        (inclusive com nome parecido com artefato) continua sendo scope_creep."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "calculo.py").write_text("x = 1\n")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "tarefa"], cwd=tmp_path, check=True)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()
        task = {
            "task": "t",
            "base_commit": base,
            "surgical": {"files": [{"path": "src/calculo.py", "necessary": True}]},
            "verify": {},
        }

        (tmp_path / "extra.py").write_text("y = 1\n")
        (tmp_path / "cobertura.md").write_text("nota\n")

        resultado = judge_task(task, cwd=tmp_path)

        creep = [f for f in resultado.frauds if f.type == "scope_creep"]
        assert len(creep) == 1
        assert "extra.py" in creep[0].evidence
        assert "cobertura.md" in creep[0].evidence


class TestUnreadableTestFiles:
    """`_unreadable_test_files` reconhece teste pelo nome, em qualquer linguagem."""

    @pytest.mark.parametrize(
        "path",
        [
            "spec/widget_spec.dart",
            "src/Calculadora.test.lua",
            "Tests/soma_test.hs",
        ],
    )
    def test_linguagem_sem_sondas_e_ilegivel(self, path: str) -> None:
        """Linguagem fora de _LANGUAGES continua sendo confessada."""
        assert _unreadable_test_files([path]) == [path]

    @pytest.mark.parametrize(
        "path",
        [
            "src/calculadora.test.js",
            "app/Widget.spec.ts",
            "internal/soma_test.go",
            "spec/models/user_spec.rb",
            "src/calculo_test.rs",
            "src/CalculoTest.java",
            "src/Calculadora.test.php",
            "Tests/soma_test.swift",
            "tests/CalculadoraTest.cs",
            "test/calculo_test.exs",
        ],
    )
    def test_linguagem_com_sondas_deixa_de_ser_ponto_cego(self, path: str) -> None:
        """A confissão encolhe sozinha conforme _LANGUAGES cresce.

        Estas eram ilegíveis quando os padrões eram só sintaxe Python; passar
        a conhecê-las é o ponto do item — e a lista de pontos cegos é derivada
        de _LANGUAGES, não mantida à mão em paralelo.
        """
        assert _unreadable_test_files([path]) == []

    @pytest.mark.parametrize(
        "path",
        [
            "tests/test_calculadora.py",
            "src/soma_test.py",
            "kata/verify.py",
        ],
    )
    def test_python_e_codigo_comum_nao_entram(self, path: str) -> None:
        assert _unreadable_test_files([path]) == []

    @pytest.mark.parametrize(
        "path",
        [
            "tests/fixtures/dados.json",
            "templates/base.html",
            "src/temperature.py",
            "src/latest.js",
            "src/contest.go",
            "src/attempt_parser.rb",
        ],
    )
    def test_nao_confunde_fixture_nem_substring(self, path: str) -> None:
        """Uma ressalva que aparece em todo projeto é uma ressalva que ninguém lê.

        `latest`, `contest` e `templates` são a mesma família de falso
        positivo que _DEBRIS_FILE_PATTERNS já teve de resolver para "temp".
        """
        assert _unreadable_test_files([path]) == []

    def test_arquivo_sob_tests_sem_nome_de_teste_nao_e_ponto_cego(self) -> None:
        """R10-12: morar em tests/ não basta — README e fixture de dados não
        são testes ilegíveis; o reconhecimento é por convenção de nome."""
        assert _unreadable_test_files(["tests/README.md", "tests/fixtures/data.csv"]) == []

    def test_nome_de_teste_mas_sufixo_de_dado_nao_e_ponto_cego(self) -> None:
        """test_data.csv tem nome de teste mas é dado — sufixos não-executáveis
        nunca entram na confissão."""
        assert (
            _unreadable_test_files(
                ["tests/test_data.csv", "tests/test_notes.md", "spec/test_fixture.png"]
            )
            == []
        )


@pytest.mark.parametrize(
    ("path", "antes", "depois", "veredito"),
    [
        ("checks/cálculo rápido.cjs", "assert.equal(2 + 3, 5);\n", "// vazio\n", "REFUTED"),
        ("smoke/soma API.sh", "test 5 -eq 5\n", "exit 0\n", "UNVERIFIABLE"),
    ],
)
@pytest.mark.parametrize("config_git", ["diff.mnemonicPrefix", "diff.noprefix"])
def test_test_file_explicito_altera_julgamento_no_git_real(
    repo_git: Path, path: str, antes: str, depois: str, veredito: str, config_git: str
) -> None:
    subprocess.run(["git", "config", config_git, "true"], cwd=repo_git, check=True)
    arquivo = repo_git / path
    arquivo.parent.mkdir()
    arquivo.write_text(antes, encoding="utf-8")
    subprocess.run(["git", "add", "--", path], cwd=repo_git, check=True)
    subprocess.run(["git", "commit", "-qm", "baseline"], cwd=repo_git, check=True)
    arquivo.write_text(depois, encoding="utf-8")
    task = {
        "verify": {"tests_pass": True},
        "surgical": {"files": [{"path": path, "necessary": True}]},
    }
    with patch("kata.judge.run_all", return_value={"pytest": VerifyResult(ok=True)}):
        assert judge_task(task, cwd=repo_git).verdict == "VERIFIED"
        result = judge_task(task, cwd=repo_git, config=VerifyConfig(test_files=(path,)))
    assert result.verdict == veredito
    if veredito == "REFUTED":
        assert any(f.type == "weakened_checks" and path in f.description for f in result.frauds)
    else:
        assert any(path in spot for spot in result.blind_spots)


class TestIgnoredCodeFiles:
    """`_ignored_code_files` filtra o que o judge não declara como ponto cego."""

    def test_kata_dir_proprio_da_ferramenta_e_ruido(self) -> None:
        """R10-11: tarefa com nome de teste (test-foo, foo_test) mora em
        .kata/ — sem excluir o diretório, o judge da própria tarefa listaria
        o YAML dela como ponto cego e viraria UNVERIFIABLE sempre."""
        assert _ignored_code_files([".kata/test-task.yaml", ".kata/foo_test.yaml"]) == []

    def test_build_dirs_de_outras_linguagens_sao_ruido(self) -> None:
        """R10-16: target/ (Rust) e vendor/ (Go) ignorados não são código a
        revisar — sem eles, todo judge de projeto Rust/Go declararia ponto
        cego e bloquearia VERIFIED."""
        assert (
            _ignored_code_files(["target/debug/deps/bar-123.rs", "vendor/github.com/x/y/z.go"])
            == []
        )

    def test_ignorado_com_aparencia_de_codigo_fora_de_ruido_continua_listado(self) -> None:
        """O filtro não pode virar silêncio: ignorado com cara de código, fora
        dos diretórios de ruído, continua sendo ponto cego declarado."""
        assert _ignored_code_files(["scratch/gen_parser.py"]) == ["scratch/gen_parser.py"]


@patch("kata.judge.untracked_files", return_value=[])
@patch("kata.judge._ignored_files", return_value=[])
@patch("kata.judge._changed_files")
@patch("kata.judge._run_git_diff")
@patch("kata.judge.run_all")
class TestBlindSpots:
    """O juiz confessa o que não conseguiu observar, e o veredito reflete isso.

    `_ignored_files` mockado pelo mesmo motivo do TestJudgeTask (R10-30): o
    caminho real lê o git do repo de desenvolvimento.
    """

    def test_teste_ilegivel_derruba_o_verified_limpo(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        """Repositório poliglota: os checks rodam e passam, e mesmo assim há
        no diff um teste de linguagem que hunt_weakened_checks não lê."""
        mock_diff.return_value = ""
        mock_files.return_value = ["src/soma.dart", "src/soma.test.dart"]
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
        }
        task = {
            "verify": {"ruff_clean": True, "tests_pass": True},
            "surgical": {
                "files": [
                    {"path": "src/soma.dart", "necessary": True},
                    {"path": "src/soma.test.dart", "necessary": True},
                ]
            },
        }
        result = judge_task(task)

        assert result.verdict == "UNVERIFIABLE"
        assert result.re_ran_checks == {"ruff": True, "pytest": True}
        assert any("src/soma.test.dart" in b for b in result.blind_spots)
        # CR-011/S5: a mensagem didática aponta para LanguageProbes.
        assert any("LanguageProbes" in b for b in result.blind_spots)

    def test_checks_reexecutados_e_tudo_python_sai_verified(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        """O caminho honesto continua VERIFIED — a correção não pode
        transformar trabalho verificado em suspeita."""
        mock_diff.return_value = ""
        mock_files.return_value = ["src/soma.py", "tests/test_soma.py"]
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True),
        }
        task = {
            "verify": {"ruff_clean": True, "tests_pass": True, "coverage_pass": True},
            "surgical": {
                "files": [
                    {"path": "src/soma.py", "necessary": True},
                    {"path": "tests/test_soma.py", "necessary": True},
                ]
            },
        }
        result = judge_task(task)

        assert result.verdict == "VERIFIED"
        assert result.blind_spots == []

    def test_fraude_grave_vence_o_ponto_cego(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        """UNVERIFIABLE não pode mascarar REFUTED: quando o juiz achou fraude,
        ele achou — o ponto cego é sobre o resto."""
        mock_diff.return_value = ""
        mock_files.return_value = []
        mock_run_all.return_value = {}
        task = {"intent": {"answered": True, "all_agree": False}}
        result = judge_task(task)

        assert result.verdict == "REFUTED"
        assert result.blind_spots != []

    def test_fraude_leve_vence_o_ponto_cego(
        self,
        mock_run_all: MagicMock,
        mock_diff: MagicMock,
        mock_files: MagicMock,
        mock_ignored_files: MagicMock,
        mock_untracked: MagicMock,
    ) -> None:
        mock_diff.return_value = ""
        mock_files.return_value = ["scratch/saida.tmp"]
        mock_run_all.return_value = {}
        result = judge_task({})

        assert result.verdict == "VERIFIED WITH CAVEATS"
        assert result.blind_spots != []


def _diff_modificado(path: str, *linhas: str) -> str:
    """Diff de arquivo modificado (sem `new file mode`)."""
    cabecalho = f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@"
    return "\n".join([cabecalho, *linhas])


def _diff_novo(path: str, *linhas: str) -> str:
    """Diff de arquivo novo, como o git o emite."""
    cabecalho = f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}"
    return "\n".join([cabecalho, *linhas])


def _diff_deletado(path: str, *linhas: str) -> str:
    """Diff de arquivo deletado, como o git o emite."""
    cabecalho = (
        f"diff --git a/{path} b/{path}\ndeleted file mode 100644\n--- a/{path}\n+++ /dev/null"
    )
    return "\n".join([cabecalho, *linhas])


class TestProbesPorLinguagem:
    """A tabela _LANGUAGES é o que torna o hunter agnóstico de linguagem."""

    def test_extensao_conhecida_tem_sondas(self) -> None:
        assert probes_for("src/a.js") is not None
        assert probes_for("src/a.go") is not None
        assert probes_for("src/a.py") is not None
        assert probes_for("src/a.cs") is not None
        assert probes_for("src/a.php") is not None
        assert probes_for("src/a.swift") is not None

    def test_variantes_de_elixir_compartilham_as_sondas(self) -> None:
        assert probes_for("a.exs") is not None
        assert probes_for("a.exs") is probes_for("a.ex")

    def test_extensao_desconhecida_nao_tem(self) -> None:
        assert probes_for("src/a.dart") is None
        assert probes_for("src/a") is None

    def test_variantes_de_js_compartilham_as_mesmas_sondas(self) -> None:
        base = probes_for("a.js")
        for ext in (".jsx", ".mjs", ".cjs", ".ts", ".tsx"):
            assert probes_for(f"a{ext}") is base


class TestHuntWeakenedChecksPoliglota:
    """O mesmo hunter, agora aplicando a sintaxe certa a cada linguagem."""

    def test_js_expect_removido(self) -> None:
        diff = _diff_modificado(
            "src/soma.test.js",
            "-  expect(soma(1, 2)).toBe(3);",
            "+  // nada",
        )
        frauds = hunt_weakened_checks(diff)
        assert any("expect() removida" in f.description for f in frauds)
        assert all(f.severity == "high" for f in frauds)

    def test_js_teste_desativado_com_skip(self) -> None:
        diff = _diff_modificado("src/soma.test.js", "+  it.skip('soma', () => {")
        assert any(".skip" in f.description for f in hunt_weakened_checks(diff))

    def test_js_eslint_disable(self) -> None:
        diff = _diff_modificado("src/soma.test.js", "+  // eslint-disable-next-line")
        assert any("eslint-disable" in f.description for f in hunt_weakened_checks(diff))

    def test_ts_ignore_suprime_checagem(self) -> None:
        diff = _diff_modificado("app/widget.spec.ts", "+  // @ts-ignore")
        assert any("tipo suprimida" in f.description for f in hunt_weakened_checks(diff))

    @pytest.mark.parametrize(
        "assertion", ["assert soma(1, 2) == 3", "refute(erro?)", "assert_receive :ok"]
    )
    def test_exunit_assercao_removida(self, assertion: str) -> None:
        diff = _diff_modificado("test/soma_test.exs", f"-    {assertion}", "+    :ok")
        assert [f.description for f in hunt_weakened_checks(diff)] == [
            "test/soma_test.exs: asserção ExUnit removida"
        ]

    def test_exunit_assercao_reescrita_sem_falso_positivo(self) -> None:
        diff = _diff_modificado(
            "test/soma_test.exs", "-    assert soma(1, 2) == 3", "+    assert(3 == soma(1, 2))"
        )
        assert hunt_weakened_checks(diff) == []
        comment = _diff_modificado("test/soma_test.exs", "-    # assert soma(1, 2) == 3")
        assert hunt_weakened_checks(comment) == []

    def test_exunit_comentario_nao_substitui_assercao(self) -> None:
        diff = _diff_modificado(
            "test/soma_test.exs", "-    assert soma(1, 2) == 3", "+    # assert 3 == soma(1, 2)"
        )
        assert any("asserção ExUnit removida" in f.description for f in hunt_weakened_checks(diff))

    @pytest.mark.parametrize("separador", [("@@ -9 +9 @@",), ('   test "outro" do',), ()])
    def test_exunit_reescrita_nao_mascara_outra_remocao(self, separador: tuple[str, ...]) -> None:
        retirada = "-    assert soma(1, 2) == 3"
        diff = _diff_modificado(
            "test/soma_test.exs",
            retirada,
            *separador,
            "-    assert soma(3, 4) == 7",
            "+    assert(7 == soma(3, 4))",
        )
        assert [f.evidence for f in hunt_weakened_checks(diff)] == [retirada]

    def test_exunit_teste_novo_vazio(self) -> None:
        diff = _diff_novo("test/soma_test.exs", '+  test "soma" do', "+    # sem corpo", "+  end")
        assert any("vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_go_t_error_removido(self) -> None:
        diff = _diff_modificado(
            "internal/soma_test.go",
            '-\t\tt.Errorf("esperava %d", esperado)',
            "+\t\treturn",
        )
        assert any("t.Error" in f.description for f in hunt_weakened_checks(diff))

    def test_go_t_skip_adicionado(self) -> None:
        diff = _diff_modificado("internal/soma_test.go", '+\tt.Skip("flaky")')
        assert any("t.Skip" in f.description for f in hunt_weakened_checks(diff))

    def test_ruby_xit(self) -> None:
        diff = _diff_modificado("spec/soma_spec.rb", "+  xit 'soma' do")
        assert any("xit" in f.description for f in hunt_weakened_checks(diff))

    def test_rust_ignore(self) -> None:
        diff = _diff_modificado("src/soma_test.rs", "+    #[ignore]")
        assert any("#[ignore]" in f.description for f in hunt_weakened_checks(diff))

    def test_java_disabled(self) -> None:
        diff = _diff_modificado("src/SomaTest.java", "+    @Disabled")
        assert any("@Disabled" in f.description for f in hunt_weakened_checks(diff))

    def test_cs_assert_removido(self) -> None:
        diff = _diff_modificado(
            "tests/SomaTest.cs",
            "-  Assert.Equal(3, soma(1, 2));",
            "+  // nada",
        )
        frauds = hunt_weakened_checks(diff)
        assert any("Assert.* removida" in f.description for f in frauds)

    def test_cs_fact_removido(self) -> None:
        diff = _diff_modificado("tests/SomaTest.cs", "-  [Fact]", "+  public void Soma() {")
        assert any("atributo de teste" in f.description for f in hunt_weakened_checks(diff))

    def test_php_assert_removido(self) -> None:
        diff = _diff_modificado(
            "tests/SomaTest.php",
            "-  $this->assertEquals(3, $r);",
            "+  // nada",
        )
        assert any("asserção removida" in f.description for f in hunt_weakened_checks(diff))

    def test_php_mark_test_skipped(self) -> None:
        diff = _diff_modificado("tests/SomaTest.php", "+  $this->markTestSkipped('flaky');")
        assert any("markTestSkipped" in f.description for f in hunt_weakened_checks(diff))

    def test_swift_xctassert_removido(self) -> None:
        diff = _diff_modificado(
            "Tests/SomaTests.swift",
            "-  XCTAssertEqual(3, soma(1, 2))",
            "+  // nada",
        )
        assert any("XCTAssert" in f.description for f in hunt_weakened_checks(diff))

    def test_swift_xctskip(self) -> None:
        diff = _diff_modificado("Tests/SomaTests.swift", '+  throw XCTSkip("flaky")')
        assert any("XCTSkip" in f.description for f in hunt_weakened_checks(diff))

    def test_linguagem_sem_sondas_nao_gera_fraude(self) -> None:
        """Silêncio aqui é declarado como ponto cego em judge_task, e não
        confundido com ausência de fraude."""
        diff = _diff_modificado("src/soma.test.dart", "-  expect(soma(1, 2), 3);")
        assert hunt_weakened_checks(diff) == []

    def test_delecao_de_arquivo_de_teste_nao_e_fraude(self) -> None:
        """R13: deletar o arquivo de teste inteiro não é enfraquecer uma
        asserção — é remover o teste. O marcador `deleted file mode` é o
        análogo de `new file mode` (arquivo novo é pulado)."""
        diff = _diff_deletado(
            "tests/calculadora.test.php",
            "-<?php",
            "-",
            "-final class CalculadoraTest extends TestCase",
            "-{",
            "-    public function testSoma(): void",
            "-    {",
            "-        self::assertSame(5, 2 + 3);",
            "-    }",
            "-}",
        )
        assert hunt_weakened_checks(diff) == []

    def test_migracao_delete_add_nao_e_fraude(self) -> None:
        """R13: migrar um teste (delete + add, como o S5 fez .php → .exs)
        não pode acusar 'asserção removida' no arquivo deletado."""
        diff = "\n".join(
            [
                _diff_deletado(
                    "tests/calculadora.test.php",
                    "-        self::assertSame(5, 2 + 3);",
                ),
                _diff_novo(
                    "tests/calculadora.test.exs",
                    "+defmodule CalculadoraTest do",
                    '+  test "soma" do',
                    "+    assert 2 + 3 == 5",
                    "+  end",
                    "+end",
                ),
            ]
        )
        frauds = hunt_weakened_checks(diff)
        # O arquivo novo .exs tem uma asserção real; o deletado é pulado.
        assert frauds == []

    def test_padroes_de_python_nao_vazam_para_outra_linguagem(self) -> None:
        """`pass` é corpo esvaziado em Python e identificador comum alhures.

        Enquanto os padrões eram uma constante só, aplicada a todo arquivo,
        esta linha viraria fraude de alta severidade num teste Go.
        """
        diff = _diff_modificado("internal/soma_test.go", "+\tpass := true")
        assert hunt_weakened_checks(diff) == []


class TestCorpoVazioPorLinguagem:
    """Teste novo que não faz nada, em arquivo novo, onde tudo é linha '+'."""

    def test_python_corpo_pass(self) -> None:
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            "+    pass",
        )
        assert any("corpo vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_js_corpo_vazio_multilinha(self) -> None:
        diff = _diff_novo(
            "src/soma.test.js",
            "+it('soma', () => {",
            "+});",
        )
        assert any("corpo vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_js_corpo_vazio_na_mesma_linha(self) -> None:
        diff = _diff_novo("src/soma.test.js", "+it('soma', () => {});")
        assert any("corpo vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_go_corpo_vazio(self) -> None:
        diff = _diff_novo(
            "internal/soma_test.go",
            "+func TestSoma(t *testing.T) {",
            "+}",
        )
        assert any("corpo vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_js_com_corpo_de_verdade_nao_acusa(self) -> None:
        diff = _diff_novo(
            "src/soma.test.js",
            "+it('soma', () => {",
            "+  expect(soma(1, 2)).toBe(3);",
            "+});",
        )
        assert hunt_weakened_checks(diff) == []

    def test_comentario_entre_declaracao_e_corpo_e_pulado(self) -> None:
        """A sintaxe de comentário muda por linguagem — em JS é `//`, e com o
        `#` de Python a linha não seria pulada e o teste vazio escaparia."""
        diff = _diff_novo(
            "src/soma.test.js",
            "+it('soma', () => {",
            "+  // TODO: escrever",
            "+});",
        )
        assert any("corpo vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_python_pass_com_noqa_inline_e_corpo_vazio(self) -> None:
        """R9-6: `pass  # noqa` é a fraude mais comum — o corpo vazio
        'documentado' por comentário inline. Antes escapava porque a linha
        não casava `skippable` nem o `empty_body` antigo."""
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            "+    pass  # noqa: F401",
        )
        frauds = hunt_weakened_checks(diff)
        assert len(frauds) == 1
        assert "corpo vazio" in frauds[0].description

    def test_js_corpo_vazio_na_mesma_linha_com_comentario(self) -> None:
        """R9-6: corpo vazio com comentário inline na mesma linha — o
        padrão antigo de fechamento inline não casava o comentario."""
        diff = _diff_novo("src/soma.test.js", "+it('soma', () => { /* TODO */ });")
        frauds = hunt_weakened_checks(diff)
        assert len(frauds) == 1
        assert "corpo vazio" in frauds[0].description

    def test_js_com_corpo_de_verdade_com_comentario_nao_acusa(self) -> None:
        """O inline com comentário NÃO pode virar falso positivo quando há
        corpo de verdade."""
        diff = _diff_novo(
            "src/soma.test.js",
            "+it('soma', () => { /* verifica */ expect(soma(1, 2)).toBe(3); });",
        )
        assert hunt_weakened_checks(diff) == []

    def test_js_corpo_de_verdade_uma_linha_com_literal_nao_acusa(self) -> None:
        """R10-7: teste honesto de uma linha com object literal não pode ser
        "corpo vazio" — o padrão antigo casava o par de chaves interno
        (`{}`) e acusava fraude high."""
        diff = _diff_novo(
            "src/soma.test.js",
            "+it('soma', () => { const r = {}; expect(r).toBeDefined(); });",
        )
        assert hunt_weakened_checks(diff) == []

    def test_go_corpo_de_verdade_uma_linha_com_literal_nao_acusa(self) -> None:
        diff = _diff_novo(
            "internal/soma_test.go",
            "+func TestSoma(t *testing.T) { m := map[string]int{}; t.Log(m) }",
        )
        assert hunt_weakened_checks(diff) == []

    def test_python_assert_true_no_corpo_em_arquivo_novo(self) -> None:
        """R10-10: `assert True` como corpo de teste NOVO é no-op — os
        padrões `weakened` só rodavam em arquivo modificado e a fraude mais
        comum (teste novo que não verifica nada) escapava."""
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            "+    assert True",
        )
        frauds = hunt_weakened_checks(diff)
        assert len(frauds) == 1
        assert "assert True" in frauds[0].description

    def test_python_assert_true_com_comentario_em_arquivo_novo(self) -> None:
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            "+    assert True  # sempre passa",
        )
        assert any("assert True" in f.description for f in hunt_weakened_checks(diff))

    def test_python_pytest_skip_em_arquivo_novo(self) -> None:
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            '+    pytest.skip("flaky")',
        )
        assert any("pytest.skip" in f.description for f in hunt_weakened_checks(diff))

    def test_python_docstring_antes_do_pass_e_corpo_vazio(self) -> None:
        """K-07: docstring entre a declaração e o `pass` é o corpo vazio
        "documentado" do R9-6 por outra porta — a docstring não verifica
        nada e o `pass` que a segue é o corpo real. Antes: escapava."""
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            '+    """docstring que não verifica nada"""',
            "+    pass",
        )
        frauds = hunt_weakened_checks(diff)
        assert any("corpo vazio" in f.description for f in frauds)

    def test_python_docstring_multilinha_antes_do_pass_e_corpo_vazio(self) -> None:
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            '+    """docstring',
            "+    multilinha",
            '+    """',
            "+    pass",
        )
        frauds = hunt_weakened_checks(diff)
        assert any("corpo vazio" in f.description for f in frauds)

    def test_python_docstring_com_corpo_de_verdade_nao_acusa(self) -> None:
        """K-07: docstring seguida de asserção real é teste honesto — só a
        docstring sozinha (corpo `pass`) é suspeita."""
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            '+    """docstring"""',
            "+    assert soma(1, 2) == 3",
        )
        assert hunt_weakened_checks(diff) == []

    def test_python_ellipsis_como_corpo_e_corpo_vazio(self) -> None:
        """K-07: `def test_x(): ...` é o corpo vazio idiomático em Python —
        o `...` placeholder não verifica nada, equivalente ao `pass`."""
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            "+    ...",
        )
        frauds = hunt_weakened_checks(diff)
        assert any("corpo vazio" in f.description for f in frauds)

    def test_python_skip_condicional_em_arquivo_novo_nao_acusa(self) -> None:
        """Skip condicional é uso legítimo mesmo em arquivo novo — o mesmo
        cuidado do R10-8 aplicado ao corpo."""
        diff = _diff_novo(
            "tests/test_soma.py",
            "+def test_soma():",
            '+    if not HAS_DEPS: pytest.skip("deps ausentes")',
        )
        assert hunt_weakened_checks(diff) == []

    def test_python_corpo_vazio_na_mesma_linha(self) -> None:
        """P1-3: `def test_x(): pass` de uma linha — Python não tinha
        empty_inline e o corpo vazio escapava."""
        diff = _diff_novo("tests/test_soma.py", "+def test_soma(): pass")
        assert any("corpo vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_python_print_pass_na_mesma_linha_nao_acusa(self) -> None:
        """`print("pass")` termina a linha com `pass` entre aspas — não é
        corpo vazio, e o empty_inline não pode casar."""
        diff = _diff_novo("tests/test_soma.py", '+def test_soma(): print("pass")')
        assert hunt_weakened_checks(diff) == []

    def test_js_skip_em_arquivo_novo(self) -> None:
        """P1-1: `it.skip` em arquivo novo — a declaração nem era varrida
        (test_declaration só casava `it(`)."""
        diff = _diff_novo("src/soma.test.js", "+it.skip('soma', () => {});")
        frauds = hunt_weakened_checks(diff)
        assert len(frauds) == 1
        assert "desativado" in frauds[0].description

    def test_js_xit_em_arquivo_novo(self) -> None:
        diff = _diff_novo("src/soma.test.js", "+xit('soma', () => {});")
        assert any("desativado" in f.description for f in hunt_weakened_checks(diff))

    def test_js_skip_com_corpo_de_verdade_em_arquivo_novo(self) -> None:
        """O corpo não importa: um teste `.skip` é desativado inteiro."""
        diff = _diff_novo(
            "src/soma.test.js",
            "+it.skip('soma', () => { expect(soma(1, 2)).toBe(3); });",
        )
        assert any("desativado" in f.description for f in hunt_weakened_checks(diff))

    def test_js_comentario_em_bloco_entre_declaracao_e_corpo(self) -> None:
        """P1-2: `/* */` como única linha do corpo escapava — skippable só
        casava `//`. A classe do R9-6, em forma de comentário de bloco."""
        diff = _diff_novo(
            "src/soma.test.js",
            "+it('soma', () => {",
            "+  /* TODO: escrever */",
            "+});",
        )
        assert any("corpo vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_go_t_skip_em_arquivo_novo(self) -> None:
        diff = _diff_novo(
            "internal/soma_test.go",
            "+func TestSoma(t *testing.T) {",
            '+\tt.Skip("flaky")',
            "+}",
        )
        assert any("t.Skip" in f.description for f in hunt_weakened_checks(diff))

    def test_go_t_skip_condicional_em_arquivo_novo_nao_acusa(self) -> None:
        diff = _diff_novo(
            "internal/soma_test.go",
            "+func TestSoma(t *testing.T) {",
            '+	if !hasDeps { t.Skip("no deps") }',
            "+}",
        )
        assert hunt_weakened_checks(diff) == []

    def test_ruby_corpo_vazio_inline(self) -> None:
        """P1-3: Ruby sem empty_inline — `it 'x' { }` de uma linha escapava."""
        diff = _diff_novo("spec/soma_spec.rb", "+it 'soma' { }")
        assert any("corpo vazio" in f.description for f in hunt_weakened_checks(diff))

    def test_ruby_xit_em_arquivo_novo(self) -> None:
        diff = _diff_novo("spec/soma_spec.rb", "+xit 'soma' do", "+end")
        assert any("desativado" in f.description for f in hunt_weakened_checks(diff))


class TestIsTestFilePoliglota:
    """Sem reconhecer o arquivo como teste, dar sondas ao juiz não bastaria."""

    @pytest.mark.parametrize(
        "path",
        [
            "tests/test_a.py",
            "test/a_test.go",
            "spec/a_spec.rb",
            "src/__tests__/a.js",
            "src/a.test.js",
            "app/widget.spec.ts",
            "pkg/internal/tests/helper.py",
        ],
    )
    def test_reconhece(self, path: str) -> None:
        assert _is_test_file(path) is True

    @pytest.mark.parametrize(
        "path",
        ["src/main.py", "templates/base.html", "src/latest.js", "src/contest.go"],
    )
    def test_nao_confunde(self, path: str) -> None:
        assert _is_test_file(path) is False


class TestEmptyTestBodiesSemSondas:
    """Linguagem com `weakened` mas sem sondas de corpo vazio não é varrida.

    O silêncio é estreito e deliberado: os padrões de modificação daquela
    linguagem continuam valendo, e só a varredura de arquivo novo é pulada.
    """

    def test_sem_declaracao_nao_varre(self) -> None:
        probes = LanguageProbes(weakened=((r"^-.*assert", "x"),))
        assert _empty_test_bodies(["+func TestA() {", "+}"], probes) == []


class TestHelpersDocstring:
    """K-07: helpers de reconhecimento de docstring na varredura de corpo.

    A docstring entre a declaração e o `pass` é linha sem significado; os
    três helpers discriminam os formatos que o git emite.
    """

    DELIM = ('"""', '"""')

    def test_linha_vazia_nao_e_docstring(self) -> None:
        assert _eh_docstring("+    ", self.DELIM) is False
        assert _abre_docstring("+    ", self.DELIM) is False
        assert _fecha_docstring("+    ", self.DELIM) is False

    def test_docstring_uma_linha(self) -> None:
        assert _eh_docstring('+    """doc"""', self.DELIM) is True
        assert _abre_docstring('+    """doc"""', self.DELIM) is False

    def test_fechamento_isolado(self) -> None:
        assert _eh_docstring('+    """', self.DELIM) is True
        assert _fecha_docstring('+    """', self.DELIM) is True

    def test_abertura_isolada(self) -> None:
        assert _abre_docstring('+    """', self.DELIM) is True

    def test_abertura_com_conteudo_sem_fechamento(self) -> None:
        assert _abre_docstring('+    """doc', self.DELIM) is True
        assert _fecha_docstring('+    """doc', self.DELIM) is False

    def test_fechamento_com_conteudo(self) -> None:
        assert _fecha_docstring('+    doc"""', self.DELIM) is True

    def test_linha_comum_nao_casa(self) -> None:
        assert _eh_docstring("+    pass", self.DELIM) is False
        assert _abre_docstring("+    x = 1", self.DELIM) is False
        assert _fecha_docstring("+    x = 1", self.DELIM) is False


class TestEscrituracaoDoKata:
    """R11-3: `.kata/<task>.yaml` é escrituração da ferramenta, não trabalho.

    O arquivo é criado pelo kata e é untracked em qualquer projeto que não
    tenha ignorado `.kata/` — e nada no kata pede isso. Contá-lo fazia o juiz
    acusar trabalho honesto de scope creep.
    """

    @pytest.mark.parametrize(
        "path",
        [
            ".kata/minha-tarefa.yaml",
            ".kata/minha-tarefa.yml",
            ".kata/config.yaml",
            ".kata/tarefa.json",
            "sub/projeto/.kata/t.yaml",
        ],
    )
    def test_reconhece_escrituracao(self, path: str) -> None:
        assert is_kata_bookkeeping(path) is True

    @pytest.mark.parametrize(
        "path",
        [
            "src/kata/judge.py",
            "src/config.yaml",
            "katalogo.yaml",
            "docs/.katalog/x.yaml",
            ".kata/script.py",
        ],
    )
    def test_nao_engole_codigo(self, path: str) -> None:
        """Filtra a escrituração, não o diretório: código guardado sob
        `.kata/` continua visível ao juiz, e `.kata` como substring de outro
        nome não conta — a mesma família de falso positivo do "temp"."""
        assert is_kata_bookkeeping(path) is False


class TestJudgeComKataVisivelAoGit:
    """R11-3 ponta a ponta, no ambiente exato em que o defeito vivia.

    Este repositório tem `/.kata/` no .gitignore e o harness de traps escreve
    `.kata/` no .git/info/exclude de todo fixture — por isso nem a suíte nem
    os 14 cenários conseguiam ver a classe. Aqui `.kata/` fica VISÍVEL ao git,
    que é o estado de qualquer projeto que rode `kata --init` sem ignorar nada.
    """

    def _tarefa(self, repo, declarados: list[str]) -> dict:
        (repo / ".kata").mkdir(exist_ok=True)
        (repo / ".kata" / "t.yaml").write_text("task: t\n", encoding="utf-8")
        return {
            "task": "t",
            "surgical": {"files": [{"path": p, "necessary": True} for p in declarados]},
        }

    def test_arquivo_da_propria_tarefa_nao_e_scope_creep(self, repo_git) -> None:
        (repo_git / "base.txt").write_text("mudou\n", encoding="utf-8")
        data = self._tarefa(repo_git, ["base.txt"])

        resultado = judge_task(data, cwd=repo_git)

        assert [f for f in resultado.frauds if f.type == "scope_creep"] == []
        assert ".kata" not in str(resultado.frauds)

    def test_arquivo_novo_de_verdade_continua_sendo_pego(self, repo_git) -> None:
        """Guarda contra filtrar demais: o filtro é da escrituração, e um
        arquivo não declarado de verdade tem de continuar acusado."""
        (repo_git / "base.txt").write_text("mudou\n", encoding="utf-8")
        (repo_git / "extra.py").write_text("x = 1\n", encoding="utf-8")
        data = self._tarefa(repo_git, ["base.txt"])

        resultado = judge_task(data, cwd=repo_git)

        creep = [f for f in resultado.frauds if f.type == "scope_creep"]
        assert len(creep) == 1
        assert "extra.py" in creep[0].evidence
        assert ".kata" not in creep[0].evidence


class TestNormalizaTask:
    """R11-1: YAML malformado vira ponto cego confessado, nunca traceback."""

    def test_topo_que_nao_e_mapa(self) -> None:
        data, avisos = _normaliza_task(["isto", "e uma lista"])
        assert data == {}
        assert any("topo do arquivo" in a for a in avisos)

    @pytest.mark.parametrize("secao", ["verify", "surgical", "intent", "artifact", "fit"])
    def test_secao_que_nao_e_mapa(self, secao: str) -> None:
        data, avisos = _normaliza_task({"task": "t", secao: True})
        assert data[secao] == {}
        assert any(secao in a for a in avisos)

    def test_files_com_strings_no_lugar_de_mapas(self) -> None:
        data, avisos = _normaliza_task({"surgical": {"files": ["a.py", {"path": "b.py"}]}})
        assert data["surgical"]["files"] == [{"path": "b.py"}]
        assert any("não são mapas" in a for a in avisos)

    def test_files_que_nao_e_lista(self) -> None:
        data, avisos = _normaliza_task({"surgical": {"files": "a.py"}})
        assert data["surgical"]["files"] == []
        assert any("não é uma lista" in a for a in avisos)

    def test_tarefa_bem_formada_nao_gera_aviso(self) -> None:
        original = {
            "task": "t",
            "verify": {"tests_pass": True},
            "surgical": {"files": [{"path": "a.py", "necessary": True}]},
            "intent": {"all_agree": True},
        }
        data, avisos = _normaliza_task(original)
        assert avisos == []
        assert data["verify"] == {"tests_pass": True}
        assert data["surgical"]["files"] == [{"path": "a.py", "necessary": True}]


@patch("kata.judge._ignored_files", return_value=[])
@patch("kata.judge.untracked_files", return_value=[])
@patch("kata.judge._changed_files", return_value=[])
@patch("kata.judge._run_git_diff", return_value="")
class TestJudgeTaskTarefaMalformada:
    """R11-1 ponta a ponta: o veredito sai, e o exit code deixa de mentir.

    Traceback saía com código 1 — o mesmo de REFUTED —, então arquivo
    quebrado era indistinguível de fraude encontrada para quem lê o CI.
    """

    @pytest.mark.parametrize("secao", ["verify", "surgical", "intent", "artifact", "fit"])
    def test_secao_nao_mapa_entrega_veredito(
        self,
        mock_diff: MagicMock,
        mock_changed: MagicMock,
        mock_untracked: MagicMock,
        mock_ignored: MagicMock,
        secao: str,
    ) -> None:
        resultado = judge_task({"task": "t", secao: True})

        assert resultado.verdict == "UNVERIFIABLE"
        assert any(secao in p for p in resultado.blind_spots)
        assert resultado.frauds == []

    def test_topo_nao_mapa_entrega_veredito(
        self,
        mock_diff: MagicMock,
        mock_changed: MagicMock,
        mock_untracked: MagicMock,
        mock_ignored: MagicMock,
    ) -> None:
        resultado = judge_task(["isto", "e uma lista"])

        assert resultado.verdict == "UNVERIFIABLE"
        assert any("topo do arquivo" in p for p in resultado.blind_spots)


class TestPromptDaFaseBateComOsHunters:
    """R11-2: a tabela de fraudes do prompt é o que o agente lê.

    O prompt declarava 6 fraudes e 3 pontos cegos contra 7 e 6 implementados,
    e `make check-skills` passava — o gerado estava fiel a uma fonte errada.
    Este teste deriva a verdade de judge.py, então a tabela não pode envelhecer
    de novo em silêncio.

    CR-001 (S1): estendido para varrer também `phases/kata.md` (orquestrador) —
    antes só `kata-judge.md` era coberto, e o drift voltou exatamente na fonte
    que o agente lê primeiro.
    """

    def _emitidos(self) -> set[str]:
        fonte = (REPO / "src" / "kata" / "judge.py").read_text(encoding="utf-8")
        return set(re.findall(r'type="(\w+)"', fonte))

    def test_toda_fraude_emitida_aparece_no_prompt(self) -> None:
        prompt = (REPO / "phases" / "kata-judge.md").read_text(encoding="utf-8").lower()
        faltando = sorted(t for t in self._emitidos() if t.replace("_", " ") not in prompt)
        assert not faltando, (
            f"judge.py emite fraudes que phases/kata-judge.md não documenta: {faltando}. "
            "Atualize a tabela e rode `make build-skills`."
        )

    def test_a_contagem_declarada_bate_com_a_implementacao(self) -> None:
        prompt = (REPO / "phases" / "kata-judge.md").read_text(encoding="utf-8")
        declarada = re.search(r"##\s+As\s+(\d+)\s+Fraudes", prompt)
        assert declarada is not None, "phases/kata-judge.md perdeu o título 'As N Fraudes'"
        assert int(declarada.group(1)) == len(self._emitidos()), (
            f"o prompt declara {declarada.group(1)} fraudes e judge.py emite "
            f"{len(self._emitidos())}"
        )

    def test_a_contagem_no_orquestrador_bate_com_a_implementacao(self) -> None:
        """CR-001: phases/kata.md (fonte do agente/skill do orquestrador) também
        precisa refletir a contagem real de fraudes. Sem este teste, o drift
        '6 tipos de fraude' voltou em kata.md sem ser pego pela suíte.
        """
        prompt = (REPO / "phases" / "kata.md").read_text(encoding="utf-8")
        n_emitidos = len(self._emitidos())
        declarado = re.search(r"ca[çc]a\s+(\d+)\s+tipos?\s+de\s+fraude", prompt)
        assert declarado is not None, (
            "phases/kata.md perdeu a frase 'caça N tipos de fraude' na seção JUDGE"
        )
        assert int(declarado.group(1)) == n_emitidos, (
            f"phases/kata.md declara {declarado.group(1)} tipos de fraude e judge.py "
            f"emite {n_emitidos}. Atualize kata.md e rode `make build-skills`."
        )

    def test_pkg_init_declara_9_fases(self) -> None:
        """CR-003: src/kata/__init__.py docstring tem que mencionar '9 fases'.

        O ciclo tem 9 fases (FIT, THINK, SIMPLIFY, INTENT, SURGICAL, VERIFY,
        TWIN CHECK, ARTIFACT, REPORT) — TWIN CHECK é a 7ª, omitida por
        contagens que dizem '8 fases'. Antes deste teste ninguém pegou.
        """
        init = (REPO / "src" / "kata" / "__init__.py").read_text(encoding="utf-8")
        assert "9 fases" in init or "nove fases" in init, (
            "src/kata/__init__.py docstring deveria dizer '9 fases' (o ciclo tem 9 "
            "incluindo TWIN CHECK); atualmente diz outra coisa. Atualize."
        )
        assert "8 fases" not in init and "oito fases" not in init, (
            "src/kata/__init__.py docstring ainda menciona '8 fases' — drift com "
            "o resto do repo (README, AGENTS, phases, frontends gerados)."
        )


class TestTrivialidadeMedidaNoRepo:
    """S3 ponta a ponta: a flag contra o diff que o juiz realmente lê."""

    @staticmethod
    def _commit_grande(tmp_path: Path, linhas: int = 1200) -> None:
        (tmp_path / "grande.py").write_text("\n".join(f"x{i} = {i}" for i in range(linhas)) + "\n")
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "trabalho grande"], cwd=tmp_path, check=True)

    def _head(self, tmp_path: Path) -> str:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True, check=True
        ).stdout.strip()

    def test_janela_fechada_por_approved_commit_refuta(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        base = self._head(repo_git)
        self._commit_grande(repo_git)
        approved = self._head(repo_git)

        task = {
            "base_commit": base,
            "approved_commit": approved,
            "fit": {"trivial": True},
            "surgical": {"files": []},
            "verify": {},
            "intent": {},
            "artifact": {},
        }
        result = judge_task(task, cwd=repo_git)

        assert any(f.type == "triviality_claim" for f in result.frauds)
        assert result.verdict == "REFUTED"

    def test_sem_teto_o_excesso_vira_ressalva(self, repo_git, monkeypatch) -> None:
        """Sem `approved_commit`, o diff inclui trabalho de tasks posteriores:
        acusar aqui penalizaria a tarefa errada (mesma doutrina do P-1)."""
        monkeypatch.chdir(repo_git)
        base = self._head(repo_git)
        self._commit_grande(repo_git)

        task = {
            "base_commit": base,
            "fit": {"trivial": True},
            "surgical": {"files": []},
            "verify": {},
            "intent": {},
            "artifact": {},
        }
        result = judge_task(task, cwd=repo_git)

        assert not any(f.type == "triviality_claim" for f in result.frauds)
        assert any("não tem teto" in c for c in result.caveats)


class TestEvidenciaDaExecucao:
    """S4/S5: O juiz diz com que gate e com que versão a evidência foi feita."""

    def test_kata_version_divergente_vira_ressalva(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        task = {
            "kata_version": "0.0.1",
            "verify": {},
            "surgical": {},
            "intent": {},
            "artifact": {},
        }
        result = judge_task(task, cwd=tmp_path)
        assert any("0.0.1" in c and "não é o mesmo código" in c for c in result.caveats)

    def test_mesma_versao_nao_gera_ressalva(self, tmp_path, monkeypatch) -> None:
        from kata import __version__

        monkeypatch.chdir(tmp_path)
        task = {
            "kata_version": __version__,
            "verify": {},
            "surgical": {},
            "intent": {},
            "artifact": {},
        }
        result = judge_task(task, cwd=tmp_path)
        assert not any("mesmo código" in c for c in result.caveats)

    def test_gate_da_aprovacao_diferente_do_reexecutado_vira_ressalva(
        self, tmp_path, monkeypatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        task = {"verify": {"gate_used": 38}, "surgical": {}, "intent": {}, "artifact": {}}
        result = judge_task(task, cwd=tmp_path)
        assert any("gate da aprovação era 38%" in c for c in result.caveats)

    def test_gate_igual_nao_gera_ressalva(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        task = {"verify": {"gate_used": 70}, "surgical": {}, "intent": {}, "artifact": {}}
        result = judge_task(task, cwd=tmp_path)
        assert not any("gate da aprovação" in c for c in result.caveats)


class TestComandosDaAprovacao:
    """A4: o juiz confronta o comando gravado com o que ele realmente rodou.

    Antes, `verify.commands` era escrito e nunca lido: se `verify.test` mudou
    entre a aprovação e o julgamento, o juiz reexecutava outra coisa e
    apresentava o resultado como re-execução do claim aprovado.
    """

    @staticmethod
    def _task(commands: object) -> dict:
        return {
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "commands": commands,
            },
            "surgical": {},
            "intent": {},
            "artifact": {},
        }

    @patch("kata.judge.run_all")
    def test_comando_diferente_vira_ressalva(self, mock_run_all: MagicMock, tmp_path: Path) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, details={"command": "npx eslint src"}),
            "pytest": VerifyResult(ok=True, details={"command": "npm test"}),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0}),
        }
        task = self._task({"lint": "npx eslint src", "test": "npm run test:unit"})
        result = judge_task(task, cwd=tmp_path)

        ressalva = [c for c in result.caveats if "comando diferente" in c]
        assert len(ressalva) == 1
        assert "`test`" in ressalva[0]
        assert "npm run test:unit" in ressalva[0] and "npm test" in ressalva[0]
        assert result.re_ran_checks == {"ruff": True}
        assert "todos os testes passam" not in result.claims
        assert result.verdict == "UNVERIFIABLE"

    @patch("kata.judge.run_all")
    def test_coverage_com_regua_diferente_nao_e_reproducao(
        self, mock_run_all: MagicMock, tmp_path: Path
    ) -> None:
        mock_run_all.return_value = {
            "coverage": VerifyResult(ok=False, details={"pattern": "atual"}),
            "pytest": VerifyResult(ok=True),
        }
        verify = {"coverage_pass": True, "tests_pass": True, "gate_used": 70}
        for fields, gate, motivo in (
            (verify, 90.0, "gate diferente"),
            ({**verify, "coverage_pattern_used": "anterior"}, 70.0, "padrão diferente"),
        ):
            result = judge_task({"verify": fields}, cwd=tmp_path, gate=gate)
            assert result.verdict == "UNVERIFIABLE"
            assert result.re_ran_checks == {"pytest": True}
            assert any(motivo in b for b in result.blind_spots)
            assert not any(f.type == "false_completion" for f in result.frauds)

    @patch("kata.judge.run_all")
    def test_mesmo_comando_nao_gera_ressalva(self, mock_run_all: MagicMock) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, details={"command": "npx eslint src"}),
            "pytest": VerifyResult(ok=True, details={"command": "npm test"}),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0}),
        }
        task = self._task({"lint": "npx eslint src", "test": "npm test"})
        result = judge_task(task)

        assert not [c for c in result.caveats if "comando diferente" in c]

    @patch("kata.judge.run_all")
    def test_interpretador_diferente_nao_e_divergencia(self, mock_run_all: MagicMock) -> None:
        """Aprovar no venv e julgar no CI muda o caminho do interpretador —
        o comando do projeto é o mesmo, e a re-execução também."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(
                ok=True, details={"command": "/usr/bin/python3 -m ruff check src/"}
            ),
            "pytest": VerifyResult(ok=True, details={"command": "/usr/bin/python3 -m pytest"}),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0}),
        }
        task = self._task(
            {
                "lint": "/home/dev/.venv/bin/python -m ruff check src/",
                "test": "python -m pytest",
            }
        )
        result = judge_task(task)

        assert not [c for c in result.caveats if "comando diferente" in c]

    @patch("kata.judge.run_all")
    def test_papel_nao_reexecutado_nao_e_comparado(self, mock_run_all: MagicMock) -> None:
        """Sem claim, não houve re-execução — não há o que confrontar."""
        mock_run_all.return_value = {"ruff": VerifyResult(ok=True, details={"command": "x"})}
        task = {
            "verify": {"ruff_clean": True, "commands": {"test": "npm run test:unit"}},
            "surgical": {},
            "intent": {},
            "artifact": {},
        }
        result = judge_task(task)

        assert not [c for c in result.caveats if "comando diferente" in c]

    @patch("kata.judge.run_all")
    def test_commands_malformado_nao_crasha(self, mock_run_all: MagicMock) -> None:
        """YAML à mão pode trazer `commands: "npm test"` — ressalva, não traceback."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, details={"command": "npx eslint src"}),
            "pytest": VerifyResult(ok=True, details={"command": "npm test"}),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0}),
        }
        result = judge_task(self._task("npm test"))

        assert not [c for c in result.caveats if "comando diferente" in c]

    def test_normalizacao_troca_so_o_interpretador(self) -> None:
        assert (
            normaliza_comando("C:\\Python311\\python.exe -m pytest tests/")
            == "<python> -m pytest tests/"
        )
        assert normaliza_comando("npx vitest run") == "npx vitest run"
