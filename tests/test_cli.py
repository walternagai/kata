"""Testes para kata.cli — helpers, steps interativos e main."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from kata import cli
from kata.verify import VerifyResult


class TestSerializeDeserialize:
    """Testa round-trip de serialização YAML/JSON."""

    def test_roundtrip_simple(self) -> None:
        data = {"task": "test", "status": "draft"}
        text = cli._serialize(data)
        result = cli._deserialize(text)
        assert result == data

    def test_roundtrip_nested(self) -> None:
        data = {
            "task": "test",
            "think": {
                "problem": "algo",
                "assumptions": ["a", "b"],
                "answered": True,
            },
        }
        text = cli._serialize(data)
        result = cli._deserialize(text)
        assert result == data

    def test_roundtrip_empty_dict(self) -> None:
        result = cli._deserialize(cli._serialize({}))
        assert result == {}

    def test_yaml_malformado_levanta_value_error(self) -> None:
        """R12: YAML malformado não pode crashar com traceback — levanta
        ValueError nomeado para o call site tratar (doutrina R11-1)."""
        malformado = "assumptions:\n  - 'string com : não quotada'\n    quebra o yaml\n"
        with pytest.raises(ValueError, match="ilegível"):
            cli._deserialize(malformado)

    def test_json_invalido_levanta_value_error(self, monkeypatch) -> None:
        """R12: JSON inválido (sem PyYAML) também vira ValueError nomeado."""
        monkeypatch.setattr("kata.cli._HAS_YAML", False)
        with pytest.raises(ValueError, match="ilegível"):
            cli._deserialize("{não é json")

    def test_lista_no_topo_levanta_value_error(self) -> None:
        """K-10: YAML com lista no topo (`- a\n- b`) não pode virar
        AttributeError no ciclo — levanta ValueError nomeado (doutrina
        R11-1). Antes, `yaml.safe_load or {}` devolvia a lista truthy e o
        ciclo morria com `'list' object has no attribute 'get'`."""
        with pytest.raises(ValueError, match="mapa no topo"):
            cli._deserialize("- a\n- b")

    @pytest.mark.parametrize("texto", ["[]", "false", "0", '""'])
    def test_topo_invalido_nao_vira_mapa_vazio(self, texto: str) -> None:
        with pytest.raises(ValueError, match="mapa no topo"):
            cli._deserialize(texto)

    def test_string_no_topo_levanta_value_error(self) -> None:
        with pytest.raises(ValueError, match="mapa no topo"):
            cli._deserialize("apenas uma string")


class TestExt:
    """Testa a extensão de arquivo (.yaml ou .json)."""

    def test_ext_returns_string(self) -> None:
        ext = cli._ext()
        assert ext in (".yaml", ".json")


class TestTaskPath:
    """Testa construção do caminho .kata/<task>.yaml."""

    def test_task_path_contains_kata_dir(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        path = cli._task_path("my-task")
        assert ".kata" in str(path)
        assert "my-task" in str(path)

    @pytest.mark.parametrize(
        "bad_name",
        [
            "../escaped",
            "../../etc/passwd",
            "sub/dir",
            "sub\\dir",
            "..",
            "",
            "   ",
            ".",
        ],
    )
    def test_rejects_path_traversal(self, tmp_path, monkeypatch, bad_name) -> None:
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit) as exc:
            cli._task_path(bad_name)
        assert exc.value.code == 1
        # nada deve ter sido criado fora de .kata/
        assert not any(tmp_path.rglob("*escaped*"))
        assert not any(tmp_path.rglob("*passwd*"))

    def test_does_not_escape_kata_dir(self, tmp_path, monkeypatch) -> None:
        """Reprodução do finding original: --init com '../foo' não deve
        conseguir escrever fora de .kata/ mesmo quando o diretório pai existe."""
        monkeypatch.chdir(tmp_path)
        cli._kata_dir().mkdir(parents=True, exist_ok=True)
        with pytest.raises(SystemExit):
            cli._init_task("../escaped-outside-kata")
        assert not (tmp_path / "escaped-outside-kata.yaml").exists()
        assert not (tmp_path.parent / "escaped-outside-kata.yaml").exists()


class TestInitTask:
    """Testa criação do template .kata/<task>.yaml."""

    def test_init_creates_file(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        cli._kata_dir().mkdir(parents=True, exist_ok=True)
        cli._init_task("test-task")

        path = cli._task_path("test-task")
        assert path.exists()

        import kata.cli as cli_mod

        data = cli_mod._deserialize(path.read_text(encoding="utf-8"))
        assert data["task"] == "test-task"
        assert data["status"] == "draft"
        assert data["fit"]["trivial"] is False
        assert data["fit"]["route"] == "code-loop"
        assert data["fit"]["task_profile"]["kind"] == "feature"
        assert data["fit"]["task_profile"]["domain"] == "coding"
        assert data["fit"]["task_profile"]["novelty"] == "medium"
        assert data["fit"]["confidence"] == "medium"
        assert data["think"]["answered"] is False

    def test_init_grava_schema_version(self, tmp_path, monkeypatch) -> None:
        """CR-014/S5: o template do --init grava schema_version no topo."""
        monkeypatch.chdir(tmp_path)
        cli._kata_dir().mkdir(parents=True, exist_ok=True)
        cli._init_task("test-task")

        import kata.cli as cli_mod

        data = cli_mod._deserialize(cli._task_path("test-task").read_text(encoding="utf-8"))
        assert data["schema_version"] == cli.SCHEMA_VERSION == 1

    def test_deserialize_rejeita_schema_futuro(self, monkeypatch) -> None:
        """K-14: a leitura valida a versão do schema — antes o mecanismo era
        write-only (o --init gravava, ninguém lia). Schema futuro falha com
        mensagem clara, nunca .get() silencioso."""
        texto = "task: t\nschema_version: 99\nstatus: draft\n"
        with pytest.raises(ValueError, match="schema_version 99"):
            cli._deserialize(texto)

    def test_deserialize_aceita_schema_ausente(self, monkeypatch) -> None:
        """K-14: YAMLs antigos sem schema_version continuam funcionando
        (tolerados como versão 1)."""
        texto = "task: t\nstatus: draft\n"
        result = cli._deserialize(texto)
        assert result["task"] == "t"

    def test_init_existing_warns(self, tmp_path, monkeypatch, capsys) -> None:
        monkeypatch.chdir(tmp_path)
        cli._kata_dir().mkdir(parents=True, exist_ok=True)
        cli._init_task("existing-task")
        cli._init_task("existing-task")  # segunda vez deve avisar
        captured = capsys.readouterr()
        assert "já existe" in captured.out


class TestCaptureBaseCommit:
    """Testa _capture_base_commit — registro do HEAD no início da tarefa."""

    def test_captures_head_in_git_repo(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()

        data = cli._capture_base_commit({})
        assert data["base_commit"] == head

    def test_does_not_overwrite_existing(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        data = cli._capture_base_commit({"base_commit": "already-set"})
        assert data["base_commit"] == "already-set"

    def test_no_git_repo_leaves_unset(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        data = cli._capture_base_commit({})
        assert "base_commit" not in data

    def test_init_task_captures_base_commit(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        cli._kata_dir().mkdir(parents=True, exist_ok=True)
        cli._init_task("with-base-commit")
        data = cli._deserialize(cli._task_path("with-base-commit").read_text(encoding="utf-8"))
        assert data["base_commit"]


class TestDetectTaskFromBranch:
    """Testa detecção de task a partir do branch git."""

    def test_detect_normal_branch(self, monkeypatch) -> None:
        mock_result = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="feature/my-task\n", stderr=""
        )
        monkeypatch.setattr("subprocess.run", lambda *a, **kw: mock_result)
        task = cli._detect_task_from_branch()
        assert task == "feature-my-task"

    def test_detect_detached_head(self, monkeypatch) -> None:
        mock_result = subprocess.CompletedProcess(args=[], returncode=0, stdout="HEAD\n", stderr="")
        monkeypatch.setattr("subprocess.run", lambda *a, **kw: mock_result)
        task = cli._detect_task_from_branch()
        assert task is None

    def test_detect_git_error(self, monkeypatch) -> None:
        monkeypatch.setattr(
            "subprocess.run",
            lambda *a, **kw: (_ for _ in ()).throw(subprocess.CalledProcessError(1, [])),
        )
        task = cli._detect_task_from_branch()
        assert task is None

    def test_detect_underscores_replaced(self, monkeypatch) -> None:
        mock_result = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="bug_fix_123\n", stderr=""
        )
        monkeypatch.setattr("subprocess.run", lambda *a, **kw: mock_result)
        task = cli._detect_task_from_branch()
        assert task == "bug-fix-123"


class TestConfirm:
    """Testa _confirm com mock de input."""

    @patch("kata.cli.sys.stdin")
    def test_confirm_non_tty_returns_default_true(self, mock_stdin) -> None:
        mock_stdin.isatty.return_value = False
        assert cli._confirm("Continuar?", default=True) is True

    @patch("kata.cli.sys.stdin")
    def test_confirm_non_tty_returns_default_false(self, mock_stdin) -> None:
        mock_stdin.isatty.return_value = False
        assert cli._confirm("Continuar?", default=False) is False

    @patch("kata.cli.input", return_value="s")
    @patch("kata.cli.sys.stdin")
    def test_confirm_yes_portuguese(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        assert cli._confirm("Continuar?", default=True) is True

    @patch("kata.cli.input", return_value="n")
    @patch("kata.cli.sys.stdin")
    def test_confirm_no_portuguese(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        assert cli._confirm("Continuar?", default=True) is False

    @patch("kata.cli.input", return_value="")
    @patch("kata.cli.sys.stdin")
    def test_confirm_empty_returns_default_true(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        assert cli._confirm("Continuar?", default=True) is True

    @patch("kata.cli.input", side_effect=EOFError)
    @patch("kata.cli.sys.stdin")
    def test_confirm_eof_returns_default(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        assert cli._confirm("Continuar?", default=True) is True


class TestAskText:
    """K-17: _ask_text trata EOF/Ctrl-C nos input() crus das fases."""

    @patch("kata.cli.input", return_value="  resposta  ")
    def test_ask_text_strips(self, mock_input) -> None:
        assert cli._ask_text("Pergunta?") == "resposta"

    @patch("kata.cli.input", side_effect=EOFError)
    def test_ask_text_eof_returns_default(self, mock_input) -> None:
        assert cli._ask_text("Pergunta?", default="fallback") == "fallback"

    @patch("kata.cli.input", side_effect=KeyboardInterrupt)
    def test_ask_text_keyboard_interrupt_returns_default(self, mock_input) -> None:
        assert cli._ask_text("Pergunta?") == ""

    @patch("kata.cli.input", return_value="")
    @patch("kata.cli.sys.stdin")
    def test_confirm_empty_returns_default_false(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        assert cli._confirm("Continuar?", default=False) is False

    @patch("kata.cli.input", side_effect=EOFError)
    @patch("kata.cli.sys.stdin")
    def test_confirm_eof_returns_default(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        assert cli._confirm("Continuar?", default=True) is True

    @patch("kata.cli.input", side_effect=KeyboardInterrupt)
    @patch("kata.cli.sys.stdin")
    def test_confirm_interrupt_returns_default(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        assert cli._confirm("Continuar?", default=False) is False

    @patch("kata.cli.input", return_value="yes")
    @patch("kata.cli.sys.stdin")
    def test_confirm_yes_english(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        assert cli._confirm("Continue?", default=False) is True


class TestPrintHeader:
    """Testa _print_header."""

    def test_prints_header_box(self, capsys) -> None:
        cli._print_header("TESTE")
        captured = capsys.readouterr()
        assert "TESTE" in captured.out
        assert "┌" in captured.out
        assert "└" in captured.out

    def test_prints_multiline_header(self, capsys) -> None:
        cli._print_header("Linha 1\nLinha 2")
        captured = capsys.readouterr()
        assert "Linha 1" in captured.out
        assert "Linha 2" in captured.out

    def test_borda_fecha_com_emoji(self, capsys) -> None:
        """R13-9: emoji ocupa duas colunas; a borda direita tem de alinhar."""
        from kata.report import _largura

        cli._print_header(" ✅  KATA CYCLE — APROVADO\nsem emoji")
        linhas = [linha for linha in capsys.readouterr().out.splitlines() if linha]

        assert {_largura(linha) for linha in linhas} == {60}


class TestStepThink:
    """Testa _step_think em modos interativo e não-interativo."""

    @patch("kata.cli.sys.stdin")
    def test_step_think_non_tty_marks_skipped_not_answered(self, mock_stdin) -> None:
        """Preencher com default não é responder. Enquanto isto gravava
        `answered: True`, um ciclo headless fazia o ciclo interativo seguinte
        pular THINK para sempre — a fase que é a premissa da ferramenta."""
        mock_stdin.isatty.return_value = False
        data: dict = {"think": {}}
        result = cli._step_think("task", data)
        assert result["think"]["answered"] is False
        assert result["think"]["skipped"] is True
        # Sem ninguém para declarar o critério, done fica vazio — o audit
        # enxerga a ausência em vez de um critério fabricado.
        assert result["done"] == ""

    def test_step_think_already_answered(self, capsys) -> None:
        data: dict = {"think": {"answered": True, "problem": "old"}}
        result = cli._step_think("task", data)
        assert result["think"]["problem"] == "old"

    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_step_think_interactive(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        mock_input.side_effect = [
            "Resolver bug X",
            "Usuário logado; DB acessível",
            "Refatorar; Ignorar",
            "Não sei o impacto em prod",
            "done = teste de fuso passa + curl /health retorna degraded",
        ]
        data: dict = {"think": {}}
        result = cli._step_think("task", data)
        assert result["think"]["problem"] == "Resolver bug X"
        assert result["think"]["assumptions"] == ["Usuário logado", "DB acessível"]
        assert result["think"]["alternatives"] == ["Refatorar", "Ignorar"]
        assert result["think"]["unknowns"] == "Não sei o impacto em prod"
        assert result["think"]["answered"] is True
        assert result["status"] == "think-complete"
        # Fable Step 1: o critério de sucesso é declarado ANTES da evidência
        assert result["done"] == "done = teste de fuso passa + curl /health retorna degraded"


@patch("kata.cli.untracked_stats", return_value=([], 0))
class TestStepSimplify:
    """Testa _step_simplify em modos interativo e não-interativo.

    untracked_stats é mockado no nível da classe: sem isso os testes leriam
    os arquivos untracked reais do repositório e passariam ou falhariam
    conforme o estado da árvore de quem roda.
    """

    @patch("kata.cli.sys.stdin")
    def test_step_simplify_non_tty(self, mock_stdin, mock_untracked) -> None:
        mock_stdin.isatty.return_value = False
        data: dict = {}
        result = cli._step_simplify("task", data)
        assert result["simplify"]["minimum_code"] is True
        assert result["simplify"]["no_single_use_abstractions"] is True
        assert result["simplify"]["no_speculative_config"] is True
        # R9-2: o fix R7-1 (skipped, não answered) tem de valer aqui também —
        # sem isto o guard de um ciclo interativo posterior pularia a fase.
        assert result["simplify"]["answered"] is False
        assert result["simplify"]["skipped"] is True

    @patch("kata.cli.sys.stdin")
    def test_step_simplify_guard_answered_nao_repergunta(
        self, mock_stdin, mock_untracked, capsys
    ) -> None:
        """K-12: SIMPLIFY respondeu (retomada de tarefa) → pula, no mesmo
        contrato de FIT/THINK/INTENT/TWIN. Antes, re-perguntava tudo."""
        mock_stdin.isatty.return_value = True
        data: dict = {"simplify": {"answered": True, "minimum_code": False}}
        result = cli._step_simplify("task", data)
        assert result["simplify"]["minimum_code"] is False
        assert "já respondido" in capsys.readouterr().out

    @patch("kata.cli._confirm")
    @patch("kata.cli._run_git")
    @patch("kata.cli.sys.stdin")
    def test_step_simplify_interactive_with_diff(
        self, mock_stdin, mock_run, mock_confirm, mock_untracked
    ) -> None:
        mock_stdin.isatty.return_value = True
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="3 files changed\n", stderr=""
        )
        mock_confirm.side_effect = [True, False, False]
        with patch("kata.cli.input", return_value=""):
            data: dict = {}
            result = cli._step_simplify("task", data)
        assert result["simplify"]["minimum_code"] is True

    @patch("kata.cli._confirm")
    @patch("kata.cli._run_git")
    @patch("kata.cli.sys.stdin")
    def test_step_simplify_no_diff_uses_staged(
        self, mock_stdin, mock_run, mock_confirm, mock_untracked
    ) -> None:
        mock_stdin.isatty.return_value = True
        # Primeiro diff vazio, segundo diff com staged changes
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
            subprocess.CompletedProcess(
                args=[], returncode=0, stdout="1 file changed\n", stderr=""
            ),
        ]
        mock_confirm.side_effect = [True, False, False]
        with patch("kata.cli.input", return_value=""):
            data: dict = {}
            result = cli._step_simplify("task", data)
        assert result["simplify"]["minimum_code"] is True

    @patch("kata.cli._confirm")
    @patch("kata.cli._run_git")
    @patch("kata.cli.sys.stdin")
    def test_step_simplify_fallback_quando_diff_head_falha(
        self, mock_stdin, mock_run, mock_confirm, mock_untracked
    ) -> None:
        """K-25: `git diff HEAD --stat` falha (repo sem commit) → fallback
        para `git diff --stat` (ramos 620-624)."""
        mock_stdin.isatty.return_value = True
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="fatal"),
            subprocess.CompletedProcess(
                args=[], returncode=0, stdout="1 file changed\n", stderr=""
            ),
        ]
        mock_confirm.side_effect = [True, False, False]
        with patch("kata.cli.input", return_value="observação importante"):
            data: dict = {}
            result = cli._step_simplify("task", data)
        assert result["simplify"]["minimum_code"] is True
        # K-25: notes preenchido é gravado (ramo 657).
        assert result["simplify"]["notes"] == "observação importante"

    @patch("kata.cli._confirm")
    @patch("kata.cli._run_git")
    @patch("kata.cli.sys.stdin")
    def test_step_simplify_no_changes(
        self, mock_stdin, mock_run, mock_confirm, mock_untracked
    ) -> None:
        mock_stdin.isatty.return_value = True
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
        ]
        mock_confirm.side_effect = [True, False, False]
        with patch("kata.cli.input", return_value="notas de teste"):
            data: dict = {}
            result = cli._step_simplify("task", data)
        assert result["simplify"]["minimum_code"] is True
        assert result["simplify"]["no_single_use_abstractions"] is True
        assert result["simplify"]["no_speculative_config"] is True
        assert "notes" not in result["simplify"]

    @patch("kata.cli._confirm")
    @patch("kata.cli._run_git")
    @patch("kata.cli.sys.stdin")
    def test_untracked_only_task_still_asks(
        self, mock_stdin, mock_run, mock_confirm, mock_untracked, capsys
    ) -> None:
        """Tarefa que só cria arquivos: `git diff` vem vazio, mas SIMPLIFY
        não pode passar sem pergunta nenhuma registrando o checklist como
        aprovado."""
        mock_stdin.isatty.return_value = True
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
        ]
        mock_untracked.return_value = (["src/servico.py"], 200)
        mock_confirm.side_effect = [True, False, True]

        with patch("kata.cli.input", return_value=""):
            result = cli._step_simplify("task", {})

        out = capsys.readouterr().out
        assert "src/servico.py" in out
        assert "200 linha(s)" in out
        assert "nenhuma alteração detectada" not in out
        assert result["simplify"]["no_single_use_abstractions"] is False


@patch("kata.verify.untracked_files", return_value=[])
class TestStepSurgical:
    """Testa _step_surgical em modos interativo e não-interativo."""

    @patch("kata.cli.sys.stdin")
    def test_step_surgical_non_tty(self, mock_stdin, mock_untracked) -> None:
        mock_stdin.isatty.return_value = False
        data: dict = {}
        result = cli._step_surgical("task", data)
        assert result["surgical"]["files"] == []
        assert result["surgical"]["removed_imports_clean"] is True
        # R9-2: o fix R7-1 (skipped, não answered) tem de valer aqui também.
        assert result["surgical"]["answered"] is False
        assert result["surgical"]["skipped"] is True

    @patch("kata.cli.sys.stdin")
    def test_step_surgical_guard_answered_nao_repergunta(
        self, mock_stdin, mock_untracked, capsys
    ) -> None:
        """K-12: SURGICAL respondeu (retomada) → pula, mesmo contrato das
        irmãs. Antes, re-perguntava arquivo por arquivo."""
        mock_stdin.isatty.return_value = True
        data: dict = {"surgical": {"answered": True, "files": []}}
        result = cli._step_surgical("task", data)
        assert result["surgical"]["files"] == []
        assert "já respondido" in capsys.readouterr().out

    @patch("kata.cli._confirm")
    @patch("kata.verify._run")
    @patch("kata.cli.sys.stdin")
    def test_step_surgical_interactive_with_files(
        self, mock_stdin, mock_run, mock_confirm, mock_untracked
    ) -> None:
        mock_stdin.isatty.return_value = True
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="src/foo.py\nsrc/bar.py\n", stderr=""
        )
        mock_confirm.side_effect = [True, True, True]
        data: dict = {}
        result = cli._step_surgical("task", data)
        assert len(result["surgical"]["files"]) == 2
        assert result["surgical"]["files"][0]["path"] == "src/foo.py"
        assert result["surgical"]["files"][0]["necessary"] is True

    @patch("kata.cli._confirm")
    @patch("kata.verify._run")
    @patch("kata.cli.sys.stdin")
    def test_step_surgical_no_diff_uses_staged(
        self, mock_stdin, mock_run, mock_confirm, mock_untracked
    ) -> None:
        mock_stdin.isatty.return_value = True
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="sem HEAD"),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="baz.py\n", stderr=""),
        ]
        mock_confirm.side_effect = [True, True]
        data: dict = {}
        result = cli._step_surgical("task", data)
        assert len(result["surgical"]["files"]) == 1
        assert result["surgical"]["files"][0]["path"] == "baz.py"


class TestStepVerify:
    """Testa _step_verify com verify mockado."""

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_all_pass(self, mock_run_all, mock_confirm, capsys) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="10 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True
        data: dict = {}
        result = cli._step_verify("my-task", data)
        assert result["verify"]["ruff_clean"] is True
        assert result["verify"]["tests_pass"] is True
        assert result["verify"]["coverage_pass"] is True
        assert result["verify"]["success_criteria_met"] is True
        assert result["status"] == "approved"
        captured = capsys.readouterr()
        assert "APROVADO" in captured.out

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.run_all")
    def test_verify_smoke_runs_only_lint(self, mock_run_all, mock_diff_stats) -> None:
        mock_diff_stats.return_value = (["src/app.py"], 3, {})
        mock_run_all.return_value = {"ruff": VerifyResult(ok=True, output="ok")}
        data = {
            "task": "t",
            "status": "think-complete",
            "done": "critério",
            "fit": {
                "answered": True,
                "reason": "ajuste local",
                "cycle": "full",
                "verification_depth": "smoke",
                "change": {"risk_flags": []},
            },
        }
        result = cli._step_verify("t", data, criterion_met=True)
        assert result["status"] == "approved"
        assert result["verify"]["ruff_clean"] is True
        assert "tests_pass" not in result["verify"]
        assert mock_run_all.call_args.kwargs["roles"] == {"ruff"}

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.run_all")
    def test_verify_targeted_skips_coverage(self, mock_run_all, mock_diff_stats) -> None:
        mock_diff_stats.return_value = (["src/app.py"], 3, {})
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="ok"),
            "pytest": VerifyResult(ok=True, output="ok"),
        }
        data = {
            "task": "t",
            "status": "think-complete",
            "done": "critério",
            "fit": {
                "answered": True,
                "reason": "ajuste local",
                "cycle": "full",
                "verification_depth": "targeted",
                "change": {"risk_flags": []},
            },
        }
        result = cli._step_verify("t", data, criterion_met=True)
        assert result["status"] == "approved"
        assert "coverage_pass" not in result["verify"]
        assert mock_run_all.call_args.kwargs["roles"] == {"ruff", "typecheck", "pytest"}

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.run_all")
    def test_verify_high_risk_forces_adversarial(self, mock_run_all, mock_diff_stats) -> None:
        mock_diff_stats.return_value = (["src/auth/login.py"], 3, {})
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="ok"),
            "pytest": VerifyResult(ok=True, output="ok"),
            "coverage": VerifyResult(ok=True, output="TOTAL 95%", details={"coverage_pct": 95.0}),
        }
        data = {
            "task": "t",
            "status": "think-complete",
            "done": "critério",
            "fit": {
                "answered": True,
                "reason": "ajuste em auth",
                "cycle": "full",
                "verification_depth": "full",
                "change": {"risk_flags": ["auth"]},
            },
        }
        result = cli._step_verify("t", data, criterion_met=True)
        assert result["fit"]["verification_depth"] == "adversarial"
        assert result["fit"]["quality_bar"] == "gate+judge"
        assert mock_run_all.call_args.kwargs["roles"] == {
            "ruff",
            "typecheck",
            "pytest",
            "coverage",
        }

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.run_all")
    def test_verify_rejects_short_cycle_when_the_diff_grows(
        self, mock_run_all, mock_diff_stats, capsys
    ) -> None:
        """P1-4: o diff real de 6 arquivos/201 linhas estoura C-S."""
        mock_diff_stats.return_value = ([f"m{i}.py" for i in range(6)], 201, {})
        data = {
            "task": "t",
            "status": "think-complete",
            "fit": {
                "answered": True,
                "reason": "mudança pequena",
                "cycle": "agile",
                "trivial": False,
                "change": {"risk_flags": []},
            },
        }
        result = cli._step_verify("t", data)
        assert result["status"] == "rejected"
        assert result["fit"]["change"]["band"] == "M"
        assert result["fit"]["recommended_cycle"] == "full"
        assert "passou do limite C-S" in capsys.readouterr().out
        mock_run_all.assert_not_called()

    @patch("kata.cli._confirm", return_value=True)
    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.run_all")
    def test_verify_aceita_borda_justificada_na_faixa_s(
        self, mock_run_all, mock_diff_stats, mock_confirm
    ) -> None:
        """R14-3: kata-fit manda gravar `trivial_kind: borda` + reason para
        2–5 arquivos; o guard recusava exatamente isso."""
        mock_diff_stats.return_value = (["src/a.py", "tests/test_a.py"], 20, {})
        mock_run_all.return_value = {"ruff": VerifyResult(ok=True, output="ok")}
        data = {
            "task": "t",
            "status": "think-complete",
            "done": "placeholders ajustados",
            "fit": {
                "answered": True,
                "reason": "placeholders em 2 arquivos, sem comportamento",
                "cycle": "trivial",
                "trivial": True,
                "trivial_kind": "borda",
                "verification_depth": "smoke",
                "change": {"risk_flags": []},
            },
        }
        result = cli._step_verify("t", data, criterion_met=True)
        assert result["fit"]["change"]["band"] == "S"
        assert result["status"] == "approved"
        mock_run_all.assert_called_once()

    @pytest.mark.parametrize(
        ("kind", "reason", "files", "lines", "mensagem"),
        [
            ("borda", "", 2, 20, "exige fit.reason"),
            ("borda", "justificada", 6, 20, "passou da borda"),
            ("strict", "justificada", 2, 20, "passou do trivial"),
            ("", "justificada", 2, 20, "passou do trivial"),
        ],
    )
    def test_escalation_guard_trivial(self, kind, reason, files, lines, mensagem) -> None:
        from kata.sizing import classify_change

        data = {
            "fit": {
                "cycle": "trivial",
                "trivial": True,
                "trivial_kind": kind,
                "reason": reason,
                "change": {"band": classify_change(files, lines)},
            }
        }
        assert mensagem in (cli._escalation_guard(data) or "")

    def test_refresh_mede_desde_o_base_commit(self, repo_git, monkeypatch) -> None:
        """R14-1: commitar antes do VERIFY zerava fit.change (0/0/T), o guard
        passava e o audit saía limpo. A janela agora é a do juiz."""
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_git, check=True, capture_output=True, text=True
        ).stdout.strip()
        for i in range(8):
            (repo_git / f"mod{i}.py").write_text(
                "".join(f"X{j} = {j}\n" for j in range(50)), encoding="utf-8"
            )
        subprocess.run(["git", "add", "-A"], cwd=repo_git, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "trabalho"], cwd=repo_git, check=True)
        monkeypatch.chdir(repo_git)
        data = {
            "base_commit": base,
            "fit": {"cycle": "agile", "trivial": False, "change": {"risk_flags": []}},
        }

        change = cli._refresh_fit_change(data)

        assert (change["files"], change["lines"], change["band"]) == (8, 400, "M")
        assert data["fit"]["recommended_cycle"] == "full"
        assert "passou do limite C-S" in (cli._escalation_guard(data) or "")

    @pytest.mark.parametrize(
        ("cfg", "esperado"),
        [
            (None, {"ruff"}),
            ({"profile": "declared", "lint": ["eslint"]}, {"ruff"}),
            ({"profile": "declared", "typecheck": ["tsc"], "test": ["t"]}, {"typecheck"}),
            ({"profile": "declared", "test": ["cargo", "test"]}, {"pytest"}),
            (
                {"profile": "declared", "coverage": ["c"], "coverage_runs_tests": True},
                {"pytest", "coverage"},
            ),
        ],
    )
    def test_smoke_usa_o_check_mais_barato_declarado(self, cfg, esperado) -> None:
        """R14-6: smoke = {ruff} fixo rodava zero checks sem lint declarado."""
        from kata.config import VerifyConfig

        config = VerifyConfig(**cfg) if cfg else None
        assert cli._smoke_roles(config) == esperado

    @patch("kata.cli.diff_stats_detail", return_value=(["src/main.rs"], 2, {}))
    @patch("kata.cli.run_all", return_value={})
    def test_verify_sem_nenhum_check_explica_a_recusa(
        self, mock_run_all, mock_diff_stats, capsys
    ) -> None:
        result = cli._step_verify("t", self._tarefa_trivial(), criterion_met=True)
        assert result["status"] == "rejected"
        assert "nenhuma verificação executada na profundidade smoke" in capsys.readouterr().out

    @staticmethod
    def _tarefa_trivial(waived=None) -> dict:
        change: dict = {"risk_flags": []}
        if waived is not None:
            change["risk_waived"] = waived
        return {
            "task": "t",
            "status": "think-complete",
            "done": "typo corrigido",
            "fit": {
                "answered": True,
                "reason": "typo",
                "cycle": "trivial",
                "trivial": True,
                "verification_depth": "smoke",
                "change": change,
            },
        }

    @patch("kata.cli.diff_stats_detail", return_value=(["docs/contract.md"], 2, {}))
    @patch("kata.cli.run_all", return_value={"ruff": VerifyResult(ok=True, output="ok")})
    def test_typo_em_doc_de_contrato_passa_trivial(self, mock_run_all, mock_diff_stats) -> None:
        """R14-5: `docs/contract.md` virava flag `api` e nenhuma rota curta passava."""
        result = cli._step_verify("t", self._tarefa_trivial(), criterion_met=True)
        assert result["fit"]["change"]["risk_flags"] == []
        assert result["status"] == "approved"

    @patch("kata.cli.diff_stats_detail", return_value=(["src/nlp/token_count.py"], 2, {}))
    @patch("kata.cli.run_all", return_value={"ruff": VerifyResult(ok=True, output="ok")})
    def test_renuncia_com_motivo_libera_e_e_anunciada(
        self, mock_run_all, mock_diff_stats, capsys
    ) -> None:
        waived = [{"flag": "auth", "reason": "token_count conta tokens de NLP"}]
        result = cli._step_verify("t", self._tarefa_trivial(waived), criterion_met=True)
        assert result["fit"]["change"]["risk_flags"] == ["auth"]
        assert result["status"] == "approved"
        assert "risco auth renunciado: token_count conta tokens de NLP" in capsys.readouterr().out

    @patch("kata.cli.diff_stats_detail", return_value=(["src/nlp/token_count.py"], 2, {}))
    @patch("kata.cli.run_all")
    def test_sem_renuncia_o_falso_positivo_ainda_bloqueia(
        self, mock_run_all, mock_diff_stats
    ) -> None:
        result = cli._step_verify("t", self._tarefa_trivial(), criterion_met=True)
        assert result["status"] == "rejected"
        mock_run_all.assert_not_called()

    @patch("kata.cli.run_all")
    def test_verify_rejects_short_cycle_for_auth(self, mock_run_all, capsys) -> None:
        """P0-5: auth não pode ser validado por ciclo trivial/agile."""
        data = {
            "task": "t",
            "status": "think-complete",
            "fit": {
                "answered": True,
                "reason": "ajuste em auth",
                "cycle": "agile",
                "trivial": True,
                "change": {"risk_flags": ["auth"]},
            },
        }
        result = cli._step_verify("t", data)
        assert result["status"] == "rejected"
        assert result["verify"]["success_criteria_met"] is False
        assert "risco estrutural" in capsys.readouterr().out
        mock_run_all.assert_not_called()

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_registra_evidencia_da_execucao(
        self, mock_run_all, mock_confirm, capsys
    ) -> None:
        """S4: gate, comandos e instante ficam no arquivo, não só no terminal.

        Antes, aprovar com `--gate 38` e com `--gate 5` produzia YAMLs
        indistinguíveis: só `coverage_pass`/`coverage_pct` sobreviviam, e o
        juiz reexecutava com o gate resolvido na hora dele.
        """
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, details={"command": "npx eslint src"}),
            "typecheck": VerifyResult(ok=True, details={"command": "npx tsc --noEmit"}),
            "pytest": VerifyResult(ok=True, details={"command": "npx vitest run"}),
            "coverage": VerifyResult(
                ok=True,
                details={
                    "coverage_pct": 39.0,
                    "gate": 38.0,
                    "command": "npx vitest run --coverage",
                },
            ),
        }
        mock_confirm.return_value = True

        data = cli._step_verify("my-task", {}, gate=38.0)

        verify = data["verify"]
        assert verify["typecheck_clean"] is True
        assert verify["gate_used"] == 38.0
        assert verify["commands"] == {
            "lint": "npx eslint src",
            "typecheck": "npx tsc --noEmit",
            "test": "npx vitest run",
            "coverage": "npx vitest run --coverage",
        }
        assert verify["ran_at"].endswith("+00:00")
        assert data["kata_version"] == cli.__version__

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_sem_typecheck_declarado_grava_nada(
        self, mock_run_all, mock_confirm, capsys
    ) -> None:
        """Sem o papel, a chave fica ausente: `null` é "não há gate de tipos",
        e `False` seria reprovar uma checagem que ninguém pediu."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0, "gate": 70.0}),
        }
        mock_confirm.return_value = True

        data = cli._step_verify("my-task", {})

        assert "typecheck_clean" not in data["verify"]

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_typecheck_reprovado_rejeita(
        self, mock_run_all, mock_confirm, capsys
    ) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "typecheck": VerifyResult(ok=False, output="src/a.ts(1,1): error TS2304"),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0, "gate": 70.0}),
        }
        mock_confirm.return_value = True

        data = cli._step_verify("my-task", {})

        assert data["verify"]["typecheck_clean"] is False
        assert data["status"] == "rejected"
        assert "TS2304" in capsys.readouterr().out

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_approved_grava_approved_commit(
        self, mock_run_all, mock_confirm, capsys, repo_git, monkeypatch
    ) -> None:
        """R14: ao aprovar, _step_verify grava approved_commit (HEAD atual) —
        o teto do diff que o JUDGE usa para não contar tasks posteriores."""
        monkeypatch.chdir(repo_git)
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()

        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="10 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True
        result = cli._step_verify("my-task", {})
        assert result["status"] == "approved"
        assert result["approved_commit"] == head

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_nao_grava_approved_commit_com_head_no_baseline(
        self, mock_run_all, mock_confirm, repo_git, monkeypatch
    ) -> None:
        """Janela vazia (artigo JSERD §6.4): aprovar antes de commitar deixava
        approved_commit == base_commit, e o JUDGE difava uma janela vazia.
        Com o HEAD ainda no baseline o teto não existe; ele só é gravado
        quando a mudança já está num commit."""
        monkeypatch.chdir(repo_git)
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="10 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True

        result = cli._step_verify("my-task", {"base_commit": head})
        assert result["status"] == "approved"
        assert "approved_commit" not in result

        (repo_git / "novo.txt").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], check=True)
        subprocess.run(["git", "commit", "-q", "-m", "tarefa"], check=True)
        novo_head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        result = cli._step_verify("my-task", {"base_commit": head})
        assert result["approved_commit"] == novo_head

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_ruff_fails(self, mock_run_all, mock_confirm, capsys) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=False, output="F401 unused import"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 10 90%", details={"coverage_pct": 90.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True
        data: dict = {}
        result = cli._step_verify("my-task", data)
        assert result["verify"]["ruff_clean"] is False
        assert result["status"] == "rejected"
        captured = capsys.readouterr()
        assert "REJEITADO" in captured.out

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_pytest_fails(self, mock_run_all, mock_confirm, capsys) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=False, output="2 failed"),
            "coverage": VerifyResult(
                ok=False, output="TOTAL 100 50 50%", details={"coverage_pct": 50.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True
        data: dict = {}
        result = cli._step_verify("my-task", data)
        assert result["verify"]["tests_pass"] is False
        assert result["status"] == "rejected"

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_check_only_mode(self, mock_run_all, mock_confirm, capsys) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        # check-only mode — não pede confirmação
        data: dict = {}
        result = cli._step_verify("check-only", data)
        assert result["verify"]["success_criteria_met"] is True
        assert result["status"] == "approved"
        captured = capsys.readouterr()
        assert "check-only" in captured.out

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_verify_nao_mapa_nao_crasha(
        self, mock_run_all, mock_confirm, capsys
    ) -> None:
        """K-11: `verify: "texto"` em YAML à mão não pode derrubar o ciclo
        com AttributeError — a seção vira {} e o VERIFY roda do zero."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True
        data: dict = {"verify": "texto estranho"}
        result = cli._step_verify("my-task", data)
        assert result["status"] == "approved"
        # K-13: aprovado não incrementa o contador de falhas.
        assert result["verify"]["attempts"] == 0

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_attempts_nao_numerico_nao_crasha(
        self, mock_run_all, mock_confirm, capsys
    ) -> None:
        """K-11: `attempts: "abc"` (YAML à mão) não pode derrubar o int()."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True
        data: dict = {"verify": {"attempts": "abc"}}
        result = cli._step_verify("my-task", data)
        # K-13: aprovado não incrementa — "abc" vira 0 na normalização.
        assert result["verify"]["attempts"] == 0
        assert result["status"] == "approved"

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_success_not_met(self, mock_run_all, mock_confirm, capsys) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = False  # sucesso NÃO satisfeito
        data: dict = {}
        result = cli._step_verify("my-task", data)
        assert result["verify"]["success_criteria_met"] is False
        assert result["status"] == "rejected"

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_shows_declared_done(self, mock_run_all, mock_confirm, capsys) -> None:
        """Fable Step 1: o VERIFY confronta o critério declarado no THINK com
        o resultado final em vez de perguntar a um critério que só existe
        agora."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True
        data: dict = {"done": "done = teste de fuso passa + curl /health degraded"}
        cli._step_verify("my-task", data)
        out = capsys.readouterr().out
        assert "declarado no THINK" in out
        assert "teste de fuso passa" in out

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_counts_attempts(self, mock_run_all, mock_confirm) -> None:
        """Fable Step 5: o VERIFY persiste um contador de tentativas na tarefa.

        K-13: o contador mede FALHAS, não execuções — execução aprovada não
        incrementa (antes, aprovado com attempts=2 virava 3 e o relatório
        dizia '3 tentativas falharam' quando uma tinha passado)."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = True
        data: dict = {"verify": {"attempts": 2}}
        result = cli._step_verify("my-task", data)
        # K-13: aprovado NÃO incrementa — falha é que conta.
        assert result["verify"]["attempts"] == 2
        assert result["verify"]["hand_back"] is False  # sucesso não devolve

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_falha_incrementa_attempts(self, mock_run_all, mock_confirm) -> None:
        """K-13: falha incrementa — 2 falhas + 1 nova = 3 → hand_back."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = False  # critério NÃO satisfeito → falha
        data: dict = {"verify": {"attempts": 2}}
        result = cli._step_verify("my-task", data)
        assert result["verify"]["attempts"] == 3
        assert result["verify"]["hand_back"] is True

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_hand_back_after_three_failures(self, mock_run_all, mock_confirm) -> None:
        """Fable Step 5: 3 tentativas falhas estouram o bound — a tarefa é
        devolvida ao usuário em vez de repetir o fix-verify para sempre."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = False  # critério ainda não satisfeito
        data: dict = {"verify": {"attempts": 2}}
        result = cli._step_verify("my-task", data)
        assert result["verify"]["attempts"] == 3
        assert result["verify"]["hand_back"] is True
        assert result["status"] == "rejected"

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_step_verify_no_hand_back_before_limit(self, mock_run_all, mock_confirm) -> None:
        """Antes do limite, a falha é um rejeitado normal — o bound só dispara
        ao estourar as tentativas."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="5 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        mock_confirm.return_value = False
        result = cli._step_verify("my-task", {})
        assert result["verify"]["attempts"] == 1
        assert result["verify"]["hand_back"] is False
        assert result["status"] == "rejected"


class TestAuditTask:
    """Testa _audit_task — graduação followed/skipped/faked (fable audit).

    O gatilho para a fase faked é o padrão do R7-1: fase "respondida" com
    conteúdo default/vazio. O audit existe para que isso seja visível, não
    silencioso.
    """

    def test_clean_task_all_followed(self) -> None:
        data = {
            "fit": {"answered": True, "reason": "feature request", "skipped": False},
            "think": {"answered": True, "problem": "bug real", "skipped": False},
            "intent": {"answered": True, "code_does": "faz X", "skipped": False},
            "verify": {
                "success_criteria_met": True,
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
            },
            "twins": {"defect_fixed": False, "searched": True},
        }
        achados = cli._audit_task(data)
        assert all(a["status"] == "followed" for a in achados)
        assert {a["fase"] for a in achados} == {"fit", "think", "intent", "verify", "twins"}

    def test_faked_think_empty_problem_is_the_r7_pattern(self) -> None:
        """R7-1: THINK 'respondido' com conteúdo vazio é um passo faked — o
        audit tem de nomear o risco concreto, não deixar passar."""
        data = {"think": {"answered": True, "problem": "", "skipped": False}}
        achados = cli._audit_task(data)
        think = next(a for a in achados if a["fase"] == "think")
        assert think["status"] == "faked"
        assert "problema errado" in think["risco"]

    def test_skipped_think_is_documented(self) -> None:
        data = {"think": {"answered": False, "skipped": True}}
        achados = cli._audit_task(data)
        think = next(a for a in achados if a["fase"] == "think")
        assert think["status"] == "skipped"
        assert think["risco"]  # skip documentado ainda tem risco nomeado

    def test_unanswered_phase_is_not_graded(self) -> None:
        """Tarefa em andamento: fase nem iniciada não é skip nem fake."""
        achados = cli._audit_task({})
        assert achados == []

    def test_topo_que_nao_e_mapa_nao_derruba_a_graduacao(self) -> None:
        """R11-1: lista no topo do arquivo dava AttributeError, e traceback
        sai com código 1 — o mesmo de audit sujo. Sem seção legível não há o
        que graduar."""
        assert cli._audit_task(["isto", "e uma lista"]) == []

    @pytest.mark.parametrize("fase", ["fit", "think", "intent", "simplify", "surgical"])
    def test_secao_que_nao_e_mapa_nao_derruba_a_graduacao(self, fase: str) -> None:
        """R11-1: `surgical: true` num YAML escrito à mão não pode virar
        traceback — a fase simplesmente não tem o que graduar."""
        achados = cli._audit_task({"task": "t", fase: True})
        assert [a for a in achados if a["fase"] == fase] == []

    def test_verify_e_twins_que_nao_sao_mapas_nao_derrubam(self) -> None:
        """R11-1: as duas seções lidas fora do laço de fases."""
        assert cli._audit_task({"verify": True, "twins": "sim"}) == []

    def test_faked_verify_claims_success_without_evidence(self) -> None:
        """VERIFY afirmando sucesso sem nenhuma checagem objetiva é faked."""
        data = {"verify": {"success_criteria_met": True}}
        achados = cli._audit_task(data)
        verify = next(a for a in achados if a["fase"] == "verify")
        assert verify["status"] == "faked"
        assert "aprovada sobre nada" in verify["risco"]

    def test_verify_with_evidence_is_followed(self) -> None:
        data = {"verify": {"success_criteria_met": True, "tests_pass": True}}
        achados = cli._audit_task(data)
        verify = next(a for a in achados if a["fase"] == "verify")
        assert verify["status"] == "followed"

    def test_faked_twins_defect_without_search(self) -> None:
        """Defeito declarado corrigido sem busca de recorrência é faked."""
        data = {"twins": {"defect_fixed": True, "searched": False}}
        achados = cli._audit_task(data)
        twins = next(a for a in achados if a["fase"] == "twins")
        assert twins["status"] == "faked"
        assert "se repetir" in twins["risco"]

    def test_twins_searched_is_followed(self) -> None:
        data = {"twins": {"defect_fixed": True, "searched": True}}
        achados = cli._audit_task(data)
        twins = next(a for a in achados if a["fase"] == "twins")
        assert twins["status"] == "followed"

    def test_fit_faked_when_reason_empty(self) -> None:
        """FIT respondido sem justificativa (default) é faked — ninguém
        classificou a tarefa."""
        data = {"fit": {"answered": True, "reason": "", "skipped": False}}
        achados = cli._audit_task(data)
        fit = next(a for a in achados if a["fase"] == "fit")
        assert fit["status"] == "faked"
        assert "mal roteada" in fit["risco"]

    def test_audit_detects_missed_escalation(self) -> None:
        """P0-4: uma mudança M/L/XL roteada como trivial/agile é degraded."""
        data = {
            "fit": {
                "answered": True,
                "reason": "feature",
                "cycle": "agile",
                "change": {"band": "M"},
            }
        }
        achados = cli._audit_task(data)
        fit = [a for a in achados if a["fase"] == "fit"]
        assert any(a["status"] == "degraded" for a in fit)
        assert any("escalonamento perdido" in a["risco"] for a in fit)

    def test_audit_ignores_missing_band_for_legacy_tasks(self) -> None:
        """Sem fit.change.band não há evidência para acusar — não inventar."""
        data = {
            "fit": {
                "answered": True,
                "reason": "feature",
                "cycle": "agile",
                "change": {},
            }
        }
        achados = cli._audit_task(data)
        fit = [a for a in achados if a["fase"] == "fit"]
        assert all(a["status"] != "degraded" for a in fit)

    def test_audit_detects_risk_on_a_short_cycle(self) -> None:
        data = {
            "fit": {
                "answered": True,
                "reason": "ajuste em auth",
                "cycle": "agile",
                "change": {"risk_flags": ["auth"]},
            }
        }
        achados = cli._audit_task(data)
        fit = [a for a in achados if a["fase"] == "fit"]
        assert any(a["status"] == "degraded" for a in fit)
        assert any("risco estrutural" in a["risco"] for a in fit)

    def test_audit_accepts_risk_on_the_full_cycle(self) -> None:
        data = {
            "fit": {
                "answered": True,
                "reason": "ajuste em auth",
                "cycle": "full",
                "change": {"risk_flags": ["auth"]},
            }
        }
        achados = cli._audit_task(data)
        fit = [a for a in achados if a["fase"] == "fit"]
        assert all(a["status"] != "degraded" for a in fit)

    def test_audit_detects_route_below_recommendation(self) -> None:
        data = {
            "fit": {
                "answered": True,
                "reason": "mudança média",
                "cycle": "agile",
                "recommended_cycle": "full",
                "recommended_reason": "mudança M exige ciclo completo",
            }
        }
        achados = cli._audit_task(data)
        fit = [a for a in achados if a["fase"] == "fit"]
        assert any(a["status"] == "degraded" for a in fit)
        assert any("abaixo da recomendação" in a["risco"] for a in fit)

    def test_audit_detects_overdimensioning(self) -> None:
        data = {
            "fit": {
                "answered": True,
                "reason": "mudança pequena",
                "cycle": "full",
                "recommended_cycle": "agile",
                "change": {"band": "S"},
            },
            "verify": {"success_criteria_met": True},
        }
        achados = cli._audit_task(data)
        fit = [a for a in achados if a["fase"] == "fit"]
        # R14-7: custo, não risco — nomeado, mas sem degradar (nem exit 1).
        assert all(a["status"] == "followed" for a in fit)
        assert any("sobredimensionamento" in a["risco"] for a in fit)
        assert any("critério satisfeito" in a["risco"] for a in fit)

    def test_sobredimensionamento_nao_reprova_o_audit(self, tmp_path, monkeypatch) -> None:
        """R14-7: escolher o ciclo completo onde o curto bastava saía 1 no CI."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "t.yaml").write_text(
            "task: t\nstatus: approved\ndone: x\n"
            "fit: {answered: true, reason: r, cycle: full, recommended_cycle: agile,"
            " change: {band: S}}\n"
            "verify: {success_criteria_met: true, ruff_clean: true}\n",
            encoding="utf-8",
        )
        monkeypatch.setattr(sys, "argv", ["kata", "--task", "t", "--audit"])
        with pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 0

    def test_audit_legacy_without_recommendation_is_not_flagged(self) -> None:
        data = {
            "fit": {
                "answered": True,
                "reason": "tarefa antiga",
                "cycle": "full",
                "change": {"band": "T"},
            }
        }
        achados = cli._audit_task(data)
        fit = [a for a in achados if a["fase"] == "fit"]
        assert all(a["status"] != "degraded" for a in fit)

    def test_simplify_e_surgical_skipped_sao_graduados(self) -> None:
        """R9-2: SIMPLIFY e SURGICAL preenchidos com default headless têm de
        aparecer no audit como skipped — antes, o audit nem os graduava e o
        relatório silenciava duas fases que ninguém respondeu."""
        data = {
            "simplify": {"answered": False, "skipped": True},
            "surgical": {"answered": False, "skipped": True},
        }
        achados = cli._audit_task(data)
        fases = {a["fase"]: a for a in achados}
        assert fases["simplify"]["status"] == "skipped"
        assert "minimalidade" in fases["simplify"]["risco"]
        assert fases["surgical"]["status"] == "skipped"
        assert "escopo extra" in fases["surgical"]["risco"]

    def test_simplify_e_surgical_respondidos_sao_followed(self) -> None:
        data = {
            "simplify": {"answered": True, "minimum_code": True},
            "surgical": {"answered": True, "files": []},
        }
        achados = cli._audit_task(data)
        fases = {a["fase"]: a for a in achados}
        assert fases["simplify"]["status"] == "followed"
        assert fases["surgical"]["status"] == "followed"

    def test_simplify_e_surgical_respondidos_sem_conteudo_sao_faked(self) -> None:
        """R10-22: `answered: true` escrito à mão SEM as chaves de conteúdo é
        faked — o mesmo contrato de THINK com problem vazio. Antes, qualquer
        answered era followed e o falso não tinha nome."""
        data = {"simplify": {"answered": True}, "surgical": {"answered": True}}
        achados = cli._audit_task(data)
        fases = {a["fase"]: a for a in achados}
        assert fases["simplify"]["status"] == "faked"
        assert "minimalidade" in fases["simplify"]["risco"]
        assert fases["surgical"]["status"] == "faked"
        assert "escopo extra" in fases["surgical"]["risco"]


class TestPrintAudit:
    """Testa _print_audit — output da graduação."""

    def test_clean_audit_says_clean(self, capsys) -> None:
        cli._print_audit(
            [
                {"fase": "think", "status": "followed", "risco": ""},
                {"fase": "verify", "status": "followed", "risco": ""},
            ]
        )
        out = capsys.readouterr().out
        assert "THINK: followed" in out
        assert "Audit limpo" in out

    def test_faked_audit_lists_risks(self, capsys) -> None:
        cli._print_audit(
            [
                {"fase": "think", "status": "faked", "risco": "problema errado"},
            ]
        )
        out = capsys.readouterr().out
        assert "THINK: faked" in out
        assert "problema errado" in out
        assert "1 fake(s)" in out

    def test_empty_audit_says_task_in_progress(self, capsys) -> None:
        cli._print_audit([])
        out = capsys.readouterr().out
        assert "nenhuma fase iniciada" in out

    def test_audit_shows_the_effective_phases(self, capsys) -> None:
        cli._print_audit(
            [{"fase": "fit", "status": "followed", "risco": ""}],
            ["fit", "think", "declare", "verify", "report"],
        )
        out = capsys.readouterr().out
        assert "Fases: fit → think → declare → verify → report" in out


class TestProfileMode:
    """P2-1: perfil do projeto e recomendação sem criar tarefa."""

    @patch("kata.cli.diff_stats_detail", return_value=([], 0, {}))
    @patch("kata.cli.project_profile")
    def test_profile_without_diff(self, mock_profile, mock_diff, capsys) -> None:
        mock_profile.return_value = {
            "profile": "M",
            "prod_loc": 1200,
            "prod_files": 12,
            "test_files": 3,
            "stacks": ["python"],
            "verification": "full",
            "gate": 70.0,
            "commands_declared": True,
        }
        assert cli._profile() == 0
        out = capsys.readouterr().out
        assert "Faixa: M" in out
        assert "Stacks: python" in out
        assert "Diff atual: nenhum" in out
        assert "depende da mudança" in out

    @patch("kata.cli.diff_stats_detail", return_value=(["a.py", "b.py", "c.py"], 42, {}))
    @patch("kata.cli.project_profile")
    def test_profile_with_diff_recommends(self, mock_profile, mock_diff, capsys) -> None:
        mock_profile.return_value = {
            "profile": "M",
            "prod_loc": 1200,
            "prod_files": 12,
            "test_files": 3,
            "stacks": ["python"],
            "verification": "full",
            "gate": 70.0,
            "commands_declared": True,
        }
        assert cli._profile() == 0
        out = capsys.readouterr().out
        assert "Diff atual: 3 arquivo(s), 42 linha(s) — faixa S" in out
        assert "Recomendação: agile" in out


class TestProfileDaTarefa:
    """--profile --task mede a janela da tarefa, não o diff contra HEAD."""

    def test_profile_com_task_ve_o_trabalho_commitado(self, repo_git, monkeypatch, capsys) -> None:
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_git, check=True, capture_output=True, text=True
        ).stdout.strip()
        for i in range(8):
            (repo_git / f"mod{i}.py").write_text(
                "".join(f"X{j} = {j}\n" for j in range(50)), encoding="utf-8"
            )
        subprocess.run(["git", "add", "-A"], cwd=repo_git, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "trabalho"], cwd=repo_git, check=True)
        (repo_git / ".kata").mkdir()
        (repo_git / ".kata" / "t.yaml").write_text(
            f"task: t\nstatus: draft\nbase_commit: {base}\nfit: {{cycle: agile}}\n",
            encoding="utf-8",
        )
        monkeypatch.chdir(repo_git)

        assert cli._profile() == 0
        assert "Diff atual: nenhum" in capsys.readouterr().out

        assert cli._profile("t") == 0
        out = capsys.readouterr().out
        assert f"janela {base[:7]}..worktree" in out
        assert "8 arquivo(s), 400 linha(s) — faixa M" in out
        assert "depende da mudança" not in out

    def test_base_que_nao_resolve_e_avisada(self, repo_git, monkeypatch, capsys) -> None:
        """Um base_commit que não resolve cai para HEAD — e o cabeçalho diz isso,
        em vez de anunciar uma janela que não foi medida."""
        (repo_git / ".kata").mkdir()
        (repo_git / ".kata" / "t.yaml").write_text(
            "task: t\nstatus: draft\nbase_commit: " + "ab" * 20 + "\n", encoding="utf-8"
        )
        monkeypatch.chdir(repo_git)
        assert cli._profile("t") == 0
        out = capsys.readouterr().out
        assert "não resolve neste repositório" in out
        assert "HEAD (sem base_commit utilizável)" in out

    def test_profile_task_inexistente_sai_1(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        assert cli._profile("nao-existe") == 1

    def test_profile_aceita_task_na_linha_de_comando(self) -> None:
        parser = cli._build_parser()
        args = parser.parse_args(["--profile", "--task", "t"])
        cli._valida_combinacoes(parser, args)  # não sai com exit 2


def _git_head(repo: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _git_commit(repo: Path, mensagem: str) -> str:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", mensagem], cwd=repo, check=True)
    return _git_head(repo)


class TestJanelaComVizinhaCarimbada:
    """R15-1: o fixture da code-review-round-15. task-a e task-b abrem no mesmo
    base_commit; task-a commita 8×50 linhas e carimba; task-b (agile) muda 1
    linha. Na 0.20.0 o VERIFY recusava task-b por faixa M."""

    def _fixture(self, repo: Path, campo_task: str = "task-b") -> str:
        (repo / ".git" / "info" / "exclude").write_text(".kata/*.yaml\n", encoding="utf-8")
        (repo / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        base = _git_commit(repo, "m")
        for i in range(8):
            (repo / f"viz{i}.py").write_text(
                "".join(f"V{j} = {j}\n" for j in range(50)), encoding="utf-8"
            )
        viz = _git_commit(repo, "vizinha")
        kata = repo / ".kata"
        kata.mkdir()
        (kata / "task-a.yaml").write_text(
            f"task: task-a\nstatus: approved\nbase_commit: {base}\napproved_commit: {viz}\n",
            encoding="utf-8",
        )
        (kata / "task-b.yaml").write_text(
            f"task: {campo_task}\nstatus: think-complete\ndone: ok\nbase_commit: {base}\n"
            "fit: {answered: true, reason: r, cycle: agile, trivial: false, "
            "verification_depth: smoke, change: {risk_flags: []}}\n",
            encoding="utf-8",
        )
        (repo / "m.py").write_text("def f():\n    return 2\n", encoding="utf-8")
        return base

    @patch("kata.cli.run_all")
    def test_verify_task_nao_conta_a_vizinha_e_diz_o_que_tirou(
        self, mock_run_all, repo_git, monkeypatch, capsys
    ) -> None:
        mock_run_all.return_value = {"ruff": VerifyResult(ok=True, output="ok")}
        self._fixture(repo_git)
        monkeypatch.chdir(repo_git)

        with patch("sys.argv", ["kata", "--verify-task", "task-b", "--criterion-met"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0, out
        assert "passou do limite" not in out
        assert "subtraído da medida: viz0.py — commit" in out
        assert "carimbado por task-a" in out
        change = cli._load_task_or_exit(cli._task_path("task-b"))["fit"]["change"]
        assert (change["files"], change["lines"], change["band"]) == (1, 2, "T")
        assert change["lines_metric"] == "numstat"
        assert [i["path"] for i in change["neighbor_subtracted"]] == [
            f"viz{i}.py" for i in range(8)
        ]
        assert {i["task"] for i in change["neighbor_subtracted"]} == {"task-a"}

    def test_refresh_usa_o_nome_do_arquivo_nao_o_campo_task(self, repo_git, monkeypatch) -> None:
        """O carimbo é chaveado pelo stem. Um `task:` divergente não pode fazer o
        carimbo da própria tarefa contar como vizinho."""
        base = _git_head(repo_git)
        for i in range(3):
            (repo_git / f"meu{i}.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
        teto = _git_commit(repo_git, "meu")
        (repo_git / ".kata").mkdir()
        (repo_git / ".kata" / "task-b.yaml").write_text(
            f"task: renomeada\nstatus: approved\nbase_commit: {base}\napproved_commit: {teto}\n",
            encoding="utf-8",
        )
        monkeypatch.chdir(repo_git)
        data = {"task": "renomeada", "base_commit": base, "fit": {"cycle": "full"}}

        change = cli._refresh_fit_change(data, "task-b")

        assert change["files"] == 3
        assert "neighbor_subtracted" not in change

    def test_report_mostra_a_subtracao(self, capsys) -> None:
        data = {
            "task": "t",
            "status": "rejected",
            "fit": {
                "change": {
                    "neighbor_subtracted": [
                        {"path": "viz0.py", "commit": "abc1234", "task": "task-a"}
                    ]
                }
            },
        }
        cli._step_report("t", data)
        assert (
            "Medida: subtraído da medida: viz0.py — commit abc1234 carimbado por task-a"
            in capsys.readouterr().out
        )

    def test_profile_task_mostra_a_subtracao(self, repo_git, monkeypatch, capsys) -> None:
        self._fixture(repo_git)
        monkeypatch.chdir(repo_git)
        assert cli._profile("task-b") == 0
        out = capsys.readouterr().out
        assert "1 arquivo(s), 2 linha(s) — faixa T" in out
        assert "subtraído da medida: viz7.py" in out


class TestProfileJanelaFechada:
    """R15-4: tarefa carimbada é medida em base..approved_commit — o que o juiz
    julga —, sem somar o que entrou na árvore depois."""

    def test_mede_ate_o_carimbo(self, repo_git, monkeypatch, capsys) -> None:
        base = _git_head(repo_git)
        (repo_git / "a.py").write_text("a = 1\n", encoding="utf-8")
        teto = _git_commit(repo_git, "tarefa")
        (repo_git / ".kata").mkdir()
        (repo_git / ".kata" / "t.yaml").write_text(
            f"task: t\nstatus: approved\nbase_commit: {base}\napproved_commit: {teto}\n",
            encoding="utf-8",
        )
        (repo_git / "depois.py").write_text("x = 1\n" * 30, encoding="utf-8")
        monkeypatch.chdir(repo_git)

        assert cli._profile("t") == 0

        out = capsys.readouterr().out
        assert f"janela fechada {base[:7]}..{teto[:7]}" in out
        assert "1 arquivo(s), 1 linha(s) — faixa T" in out


class TestLinesMetric:
    """R15-7: `fit.change.lines_metric` marca a régua; valor estranho é erro."""

    def test_valor_desconhecido_e_rejeitado(self) -> None:
        erros = cli._validate_fit_fields({"fit": {"change": {"lines_metric": "added"}}})
        assert any("lines_metric" in e for e in erros)

    def test_numstat_e_vazio_passam(self) -> None:
        for valor in ("numstat", ""):
            assert cli._validate_fit_fields({"fit": {"change": {"lines_metric": valor}}}) == []


class TestMainInit:
    """Testa o modo --init via main()."""

    @patch("kata.cli._init_task")
    @patch("kata.cli._kata_dir")
    def test_main_init_creates_task(self, mock_kata_dir, mock_init) -> None:
        from pathlib import Path

        mock_kata_dir.return_value = Path("/tmp/.kata")
        with patch("sys.argv", ["kata", "--init", "new-task"]):
            cli.main()
        mock_init.assert_called_once_with("new-task")

    def test_main_init_creates_directory_and_file(self, tmp_path, monkeypatch) -> None:
        """Testa que --init cria .kata/ e o arquivo da tarefa no CWD real."""
        monkeypatch.chdir(tmp_path)
        with patch("sys.argv", ["kata", "--init", "init-task"]):
            cli.main()
        # Arquivo deve ter sido criado no CWD real (sem mock de _kata_dir)
        ext = cli._ext()
        task_file = tmp_path / ".kata" / f"init-task{ext}"
        assert task_file.exists()


class TestMainVersion:
    """Testa a flag --version."""

    def test_version_prints_and_exits(self, capsys) -> None:
        from kata import __version__

        with patch("sys.argv", ["kata", "--version"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 0
        captured = capsys.readouterr()
        assert __version__ in captured.out

    def test_version_matches_pyproject(self) -> None:
        """A versão vive em pyproject.toml e em __init__.py. Nada travava as
        duas, então bastava bumpar uma para `--version` passar a mentir."""
        import tomllib
        from pathlib import Path

        from kata import __version__

        pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
        declarada = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
        assert __version__ == declarada

    def test_changelog_menciona_a_versao_atual(self) -> None:
        """F5: sem CHANGELOG rastreado, a única trilha era o `git log`.

        Quem instala pelo PyPI não tem o checkout, e "o que mudou desde a
        versão que eu tenho" ficava sem resposta. O teste impede a segunda
        forma de mentir: bumpar a versão e deixar a seção antiga.
        """
        import re
        from pathlib import Path

        from kata import __version__

        changelog = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
        texto = changelog.read_text(encoding="utf-8")
        assert re.search(rf"^## {re.escape(__version__)} —", texto, re.MULTILINE), (
            f"CHANGELOG.md não tem seção para a versão {__version__}"
        )


class TestMainHelp:
    """A21: a ajuda é a primeira superfície que um projeto não-Python lê."""

    def test_help_fala_em_papel_nao_em_ferramenta(self, capsys) -> None:
        """`--ruff-paths "Caminhos para ruff check"` é ruído num projeto eslint.

        O nome da ferramenta pode ficar onde ele é a bandeira do flag; o texto
        que explica o papel tem de falar em papel.
        """
        with patch("sys.argv", ["kata", "--help"]), pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 0
        saida = capsys.readouterr().out

        assert "Caminhos para o lint" in saida
        assert "Caminhos para o teste" in saida
        assert "Caminhos para ruff" not in saida
        assert "Caminhos para pytest" not in saida


class TestMainCheckOnly:
    """Testa o modo --check-only via main()."""

    @patch("kata.cli.run_all")
    def test_check_only_nao_cria_kata_dir(self, mock_run_all, tmp_path, monkeypatch) -> None:
        """R13-9: o CI roda `--check-only` e não grava nada — nem o diretório."""
        mock_run_all.return_value = {"ruff": VerifyResult(ok=True)}
        monkeypatch.chdir(tmp_path)

        with patch("sys.argv", ["kata", "--check-only"]):
            with pytest.raises(SystemExit):
                cli.main()

        assert not (tmp_path / ".kata").exists()

    @patch("kata.cli.run_all")
    @patch("kata.cli._kata_dir")
    def test_check_only_approved(self, mock_kata_dir, mock_run_all, tmp_path, monkeypatch) -> None:

        mock_kata_dir.return_value = tmp_path / ".kata"
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, output="All clear"),
            "pytest": VerifyResult(ok=True, output="10 passed"),
            "coverage": VerifyResult(
                ok=True, output="TOTAL 100 5 95%", details={"coverage_pct": 95.0, "gate": 70.0}
            ),
        }
        monkeypatch.chdir(tmp_path)
        with patch("sys.argv", ["kata", "--check-only"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 0

    @patch("kata.cli.run_all")
    @patch("kata.cli._kata_dir")
    def test_check_only_rejected(self, mock_kata_dir, mock_run_all, tmp_path, monkeypatch) -> None:

        mock_kata_dir.return_value = tmp_path / ".kata"
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=False, output="F401"),
            "pytest": VerifyResult(ok=False, output="2 failed"),
            "coverage": VerifyResult(
                ok=False, output="TOTAL 100 50 50%", details={"coverage_pct": 50.0, "gate": 70.0}
            ),
        }
        monkeypatch.chdir(tmp_path)
        with patch("sys.argv", ["kata", "--check-only"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 1


class TestAncoraDeBaseline:
    """B1: `base_commit` escrito à mão deixava o juiz sem registro independente.

    Medido na revisão de 2026-10-30: `kata-agile` (YAML escrito à mão, com
    `base_commit` no arquivo) saiu UNVERIFIABLE, e `release-0-9-1` (base
    capturado pelo CLI) saiu VERIFIED — na mesma sessão, com o mesmo código.
    O retorno antecipado de `_capture_base_commit` era a diferença.
    """

    def test_base_commit_declarado_avisa_que_falta_ancora(self, repo_git, monkeypatch, capsys):
        from kata.judge import _read_baseline_ref

        monkeypatch.chdir(repo_git)
        data = {"base_commit": "0" * 40}

        cli._capture_base_commit(data, task="tarefa-escrita-a-mao")

        saida = capsys.readouterr().out
        assert "sem âncora Git" in saida
        assert "UNVERIFIABLE" in saida
        # Não criamos a âncora tardiamente: criada depois do trabalho, ela
        # provaria menos que a ausência dela.
        assert _read_baseline_ref("tarefa-escrita-a-mao") is None

    def test_base_commit_capturado_cria_ancora_sem_aviso(self, repo_git, monkeypatch, capsys):
        from kata.judge import _read_baseline_ref

        monkeypatch.chdir(repo_git)
        data: dict = {}

        cli._capture_base_commit(data, task="tarefa-normal")

        assert data["base_commit"]
        assert _read_baseline_ref("tarefa-normal") == data["base_commit"]
        assert "sem âncora" not in capsys.readouterr().out


class TestMainVerifyTask:
    """`--verify-task`: o gate de um ciclo curto, gravado na tarefa.

    Existe porque `--check-only` roda a verificação num dict local e não
    grava nada, e `--task` é mutuamente exclusivo com ele. Sem este modo, um
    orquestrador que não percorre as 9 fases teria de transcrever `verify.*`
    à mão — e evidência digitada é afirmação, não observação.
    """

    def _cria_tarefa(self, nome: str = "agil", done: str = "o gate passa") -> Path:
        cli._init_task(nome)
        path = cli._task_path(nome)
        data = cli._load_task_or_exit(path)
        data["done"] = done
        data["status"] = "think-complete"
        cli._save_task(path, data)
        return path

    @patch("kata.cli.run_all")
    def test_grava_evidencia_e_aprova(self, mock_run_all, repo_git, monkeypatch) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, details={"command": "ruff check"}),
            "pytest": VerifyResult(ok=True, details={"command": "pytest -q"}),
            "coverage": VerifyResult(
                ok=True,
                details={"coverage_pct": 91.0, "gate": 70.0, "command": "pytest --cov"},
            ),
        }
        monkeypatch.chdir(repo_git)
        path = self._cria_tarefa()

        with patch("sys.argv", ["kata", "--verify-task", "agil", "--criterion-met"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        assert exc.value.code == 0
        data = cli._load_task_or_exit(path)
        assert data["status"] == "approved"
        assert data["verify"]["ruff_clean"] is True
        assert data["verify"]["success_criteria_met"] is True
        assert data["verify"]["gate_used"] == 70.0
        assert data["verify"]["commands"]["test"] == "pytest -q"
        assert data["verify"]["ran_at"]
        assert data["kata_version"] == cli.__version__

    @patch("kata.cli.run_all")
    def test_recusa_tarefa_inexistente(self, mock_run_all, repo_git, monkeypatch, capsys) -> None:
        monkeypatch.chdir(repo_git)
        with patch("sys.argv", ["kata", "--verify-task", "nao-existe", "--criterion-met"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        assert exc.value.code == 1
        # Não gaste a execução do gate numa tarefa que não existe.
        assert mock_run_all.called is False
        assert "--init" in capsys.readouterr().out

    def test_sem_criterion_met_e_sem_terminal_e_erro_de_uso(self, repo_git, monkeypatch) -> None:
        """Sem TTY ninguém afirmou o critério. Aprovar aqui seria o "assumido
        satisfeito" do --check-only aplicado a uma tarefa que declarou `done`."""
        monkeypatch.chdir(repo_git)
        self._cria_tarefa()
        with patch("sys.argv", ["kata", "--verify-task", "agil"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2

    @patch("kata.cli.run_all")
    def test_criterion_not_met_rejeita(self, mock_run_all, repo_git, monkeypatch) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0, "gate": 70.0}),
        }
        monkeypatch.chdir(repo_git)
        path = self._cria_tarefa()

        with patch("sys.argv", ["kata", "--verify-task", "agil", "--no-criterion-met"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        assert exc.value.code == 1
        data = cli._load_task_or_exit(path)
        assert data["status"] == "rejected"
        assert data["verify"]["success_criteria_met"] is False

    @patch("kata.cli.run_all")
    def test_sem_done_nao_aprova(self, mock_run_all, repo_git, monkeypatch, capsys) -> None:
        """Aprovar sem `done` produziria um `approved` que o report classifica
        como INCONSISTENTE (consistency_failures)."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0, "gate": 70.0}),
        }
        monkeypatch.chdir(repo_git)
        path = self._cria_tarefa(done="")

        with patch("sys.argv", ["kata", "--verify-task", "agil", "--criterion-met"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        assert exc.value.code == 1
        assert cli._load_task_or_exit(path)["verify"]["success_criteria_met"] is False
        assert "'done' não declarado" in capsys.readouterr().out

    def test_criterion_met_sem_verify_task_e_erro_de_uso(self) -> None:
        with patch("sys.argv", ["kata", "--criterion-met"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2

    def test_verify_task_com_task_e_erro_de_uso(self) -> None:
        with patch("sys.argv", ["kata", "--verify-task", "a", "--task", "b", "--criterion-met"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2


class TestMainArtifactTask:
    """`--artifact-task`: a fase ARTIFACT sem o ciclo interativo."""

    def _cria_tarefa(self, nome: str, auth: dict | None = None) -> Path:
        cli._init_task(nome)
        path = cli._task_path(nome)
        data = cli._load_task_or_exit(path)
        data["done"] = "gate passa"
        data["status"] = "approved"
        if auth is not None:
            data["auth"] = auth
        cli._save_task(path, data)
        return path

    def test_tarefa_inexistente_sai_1(self, repo_git, monkeypatch, capsys) -> None:
        monkeypatch.chdir(repo_git)
        with patch("sys.argv", ["kata", "--artifact-task", "nao-existe"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1
        assert "--init" in capsys.readouterr().out

    @pytest.mark.parametrize("terminal", [False, True])
    def test_acao_sem_auth_falha_e_grava_owed(self, repo_git, monkeypatch, terminal) -> None:
        """O modo avulso nunca pede nem registra autorização ausente."""
        monkeypatch.chdir(repo_git)
        monkeypatch.setattr("sys.stdin.isatty", lambda: terminal)
        auth = {"action_taken": True, "authorized": False, "quote": ""}
        path = self._cria_tarefa("agil", auth=auth)

        with (
            patch("sys.argv", ["kata", "--artifact-task", "agil"]),
            patch("builtins.input", side_effect=AssertionError("prompt inesperado")),
            pytest.raises(SystemExit) as exc,
        ):
            cli.main()

        assert exc.value.code == 1
        data = cli._load_task_or_exit(path)
        assert data["auth"] == auth
        artifact = data["artifact"]
        assert artifact["auth_owed"] is True
        assert artifact["auth_present"] is False

    def test_nada_devido_sai_0(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        path = self._cria_tarefa("limpa")

        with patch("sys.argv", ["kata", "--artifact-task", "limpa"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        assert exc.value.code == 0
        artifact = cli._load_task_or_exit(path)["artifact"]
        assert artifact["auth_owed"] is False
        assert artifact["intent_owed"] is False

    def test_aceita_alias_file_em_surgical(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        path = self._cria_tarefa("agil")
        data = cli._load_task_or_exit(path)
        data["surgical"] = {"files": [{"file": "src/app.py", "necessary": True}]}
        cli._save_task(path, data)

        with (
            patch("sys.argv", ["kata", "--artifact-task", "agil"]),
            pytest.raises(SystemExit) as exc,
        ):
            cli.main()
        assert exc.value.code == 1
        assert cli._load_task_or_exit(path)["artifact"]["intent_owed"] is True

    def test_exclusivo_com_verify_task(self) -> None:
        with patch(
            "sys.argv", ["kata", "--artifact-task", "a", "--verify-task", "b", "--criterion-met"]
        ):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2


class TestModosSemVerificacao:
    """REPORT, AUDIT e ARTIFACT leem a tarefa, não o config de VERIFY."""

    @pytest.mark.parametrize(
        ("modo", "saida"),
        [
            (["--report", "--task", "t"], "KATA CYCLE — APROVADO"),
            (["--audit", "--task", "t"], "AUDIT — Graduação"),
            (["--artifact-task", "t"], "Resultado salvo"),
        ],
    )
    def test_config_invalido_nao_bloqueia(self, repo_git, monkeypatch, capsys, modo, saida) -> None:
        monkeypatch.chdir(repo_git)
        path = cli._task_path("t")
        cli._save_task(
            path,
            {
                "task": "t",
                "status": "approved",
                "done": "gate passa",
                "verify": {"success_criteria_met": True, "tests_pass": True},
            },
        )
        anterior = path.read_bytes()
        config = path.with_name("config.yaml")
        config.write_text("verify: [\n", encoding="utf-8")
        with patch("sys.argv", ["kata", *modo]), pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 0
        assert saida in capsys.readouterr().out
        if modo[0] == "--artifact-task":
            assert cli._load_task_or_exit(path)["artifact"]["intent_owed"] is False
        else:
            assert path.read_bytes() == anterior
        assert config.read_text(encoding="utf-8") == "verify: [\n"

    @pytest.mark.parametrize(
        "modo", [["--verify-task", "t", "--criterion-met"], ["--judge", "--task", "t"]]
    )
    def test_config_invalido_ainda_bloqueia_verify_e_judge(
        self, tmp_path, monkeypatch, capsys, modo
    ) -> None:
        monkeypatch.chdir(tmp_path)
        path = cli._task_path("t")
        cli._save_task(path, {"task": "t", "status": "approved"})
        path.with_name("config.yaml").write_text("verify: [\n", encoding="utf-8")
        with (
            patch("sys.argv", ["kata", *modo]),
            patch("kata.cli._step_verify") as verify,
            patch("kata.cli.judge_task") as judge,
            pytest.raises(SystemExit) as exc,
        ):
            cli.main()
        assert exc.value.code == 1
        assert "config.yaml" in capsys.readouterr().out
        verify.assert_not_called()
        judge.assert_not_called()

    @pytest.mark.parametrize(
        ("modo", "conteudo", "campo"),
        [
            (["--artifact-task", "t"], "surgical: true\n", "surgical:"),
            (["--artifact-task", "t"], "surgical: {files: null}\n", "surgical.files:"),
            (["--artifact-task", "t"], "surgical: {files: {}}\n", "surgical.files:"),
            (["--artifact-task", "t"], "surgical: {files: [x.py]}\n", "surgical.files[0]:"),
            (
                ["--artifact-task", "t"],
                "surgical: {files: [{path: 42}]}\n",
                "surgical.files[0].path:",
            ),
            (["--report", "--task", "t"], "think: []\n", "think:"),
            (["--report", "--task", "t"], "verify: {coverage_pct: 90%}\n", "verify.coverage_pct:"),
            (
                ["--report", "--task", "t"],
                "surgical: {files: [{file: 42}]}\n",
                "surgical.files[0].file:",
            ),
            (
                ["--audit", "--task", "t"],
                "preflight: {skills_missing: [42]}\n",
                "preflight.skills_missing:",
            ),
            (["--audit", "--task", "t"], "surgical: {files: [x.py]}\n", "surgical.files[0]:"),
        ],
    )
    def test_campo_invalido_nao_regrava(
        self, tmp_path, monkeypatch, capsys, modo, conteudo, campo
    ) -> None:
        monkeypatch.chdir(tmp_path)
        path = cli._task_path("t")
        path.parent.mkdir()
        original = ("task: t\nstatus: approved\n" + conteudo).encode()
        path.write_bytes(original)
        with patch("sys.argv", ["kata", *modo]), pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 1
        assert f"{path.name}: {campo}" in capsys.readouterr().out
        assert path.read_bytes() == original


class TestDetectCovSource:
    """Testa detecção automática do pacote fonte de coverage."""

    def test_detects_from_pyproject_toml(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pyproject.toml").write_text(
            '[tool.coverage.run]\nsource = ["kata"]\n', encoding="utf-8"
        )
        assert cli._detect_cov_source() == "kata"

    def test_multiplas_sources_retornam_lista(self, tmp_path, monkeypatch) -> None:
        """R12-02: com 2+ sources, o pyproject declara o projeto inteiro — a
        detecção devolve a lista completa, e o --cov mede todas (uma flag por
        source), em vez de só a primeira."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pyproject.toml").write_text(
            '[tool.coverage.run]\nsource = ["src/kata", "scripts/build_skills.py", '
            '"eval/run_traps.py"]\n',
            encoding="utf-8",
        )
        assert cli._detect_cov_source() == [
            "src/kata",
            "scripts/build_skills.py",
            "eval/run_traps.py",
        ]

    def test_fallback_when_pyproject_missing(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        assert cli._detect_cov_source() == "src"

    def test_fallback_when_source_missing(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pyproject.toml").write_text(
            "[tool.ruff]\nline-length = 100\n", encoding="utf-8"
        )
        assert cli._detect_cov_source() == "src"

    def test_pyproject_malformado_loga_warning_e_fallback(
        self, tmp_path, monkeypatch, caplog
    ) -> None:
        """CR-009/S4: pyproject.toml malformado não pode ser engolido em
        silêncio — o --cov rodaria contra um source que o projeto não
        declarou. Avisa e degrada para o fallback."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pyproject.toml").write_text(
            "[tool.coverage.run\nsource = ['quebrado']\n", encoding="utf-8"
        )
        with caplog.at_level("WARNING", logger="kata.cli"):
            assert cli._detect_cov_source() == "src"
        assert any("pyproject.toml ilegível" in r.message for r in caplog.records)

    def test_pyproject_ilegivel_loga_warning_e_fallback(
        self, tmp_path, monkeypatch, caplog
    ) -> None:
        """CR-009/S4: pyproject.toml com bytes inválidos (UnicodeDecodeError)
        também avisa em vez de engolir."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pyproject.toml").write_bytes(b"\xff\xfe\x00\x01")
        with caplog.at_level("WARNING", logger="kata.cli"):
            assert cli._detect_cov_source() == "src"
        assert any("pyproject.toml ilegível" in r.message for r in caplog.records)

    def test_include_sem_source_usa_a_superficie_do_projeto(self, tmp_path, monkeypatch) -> None:
        """A16: `source` recusa caminho de arquivo (CR-006/S4), então projetos
        que querem medir arquivos declaram `include`. Cair no fallback `src`
        media 97,0% onde o gate do projeto media 95,0%."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pyproject.toml").write_text(
            '[tool.coverage.run]\ninclude = ["src/kata/*", "scripts/build_skills.py"]\n',
            encoding="utf-8",
        )
        assert cli._detect_cov_source() == "."

    def test_source_tem_precedencia_sobre_include(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pyproject.toml").write_text(
            '[tool.coverage.run]\nsource = ["kata"]\ninclude = ["src/kata/*"]\n',
            encoding="utf-8",
        )
        assert cli._detect_cov_source() == "kata"

    def test_omit_sem_include_mantem_o_fallback(self, tmp_path, monkeypatch) -> None:
        """Só `omit` não define superfície: o default `src` continua certo."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "pyproject.toml").write_text(
            '[tool.coverage.run]\nomit = ["tests/*"]\n', encoding="utf-8"
        )
        assert cli._detect_cov_source() == "src"


class TestCwdHelper:
    """Testa _cwd e _kata_dir."""

    def test_cwd_returns_path(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        assert cli._cwd() == tmp_path

    def test_kata_dir_returns_cwd_plus_kata(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        result = cli._kata_dir()
        assert result == tmp_path / ".kata"


class TestPickTask:
    """Testa _pick_task: menu interativo e recusa em modo não-interativo."""

    @patch("kata.cli.sys.stdin")
    def test_pick_task_non_tty_exige_task(self, mock_stdin, capsys) -> None:
        """M4 (revisão completa 2026-10): sem terminal não há como perguntar.

        Inventar `untitled` fazia duas execuções compartilharem o mesmo
        registro de fases, herdando o que a anterior gravou.
        """
        mock_stdin.isatty.return_value = False
        with pytest.raises(SystemExit) as exc:
            cli._pick_task()
        assert exc.value.code == 2
        assert "--task" in capsys.readouterr().out

    @patch("kata.cli.input", return_value="nova-tarefa")
    @patch("kata.cli._detect_task_from_branch", return_value=None)
    @patch("kata.cli.sys.stdin")
    def test_pick_task_interactive_no_existing(self, mock_stdin, mock_branch, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        # Sem branch detectado e sem tarefas existentes
        with patch("kata.cli._kata_dir") as mock_kata_dir:
            from pathlib import Path

            mock_kata_dir.return_value = Path("/tmp/.kata")
            with patch("kata.cli.Path.glob", return_value=[]):
                result = cli._pick_task()
        assert result == "nova-tarefa"

    @patch("kata.cli.input", return_value="")
    @patch("kata.cli._detect_task_from_branch", return_value=None)
    @patch("kata.cli.sys.stdin")
    def test_pick_task_interactive_empty_name_returns_untitled(
        self, mock_stdin, mock_branch, mock_input
    ) -> None:
        mock_stdin.isatty.return_value = True
        with patch("kata.cli._kata_dir") as mock_kata_dir:
            from pathlib import Path

            mock_kata_dir.return_value = Path("/tmp/.kata")
            with patch("kata.cli.Path.glob", return_value=[]):
                result = cli._pick_task()
        assert result == "untitled"

    @patch("kata.cli.input", return_value="../../etc/passwd")
    @patch("kata.cli._detect_task_from_branch", return_value=None)
    @patch("kata.cli.sys.stdin")
    def test_pick_task_interactive_traversal_returns_untitled(
        self, mock_stdin, mock_branch, mock_input
    ) -> None:
        mock_stdin.isatty.return_value = True
        with patch("kata.cli._kata_dir") as mock_kata_dir:
            from pathlib import Path

            mock_kata_dir.return_value = Path("/tmp/.kata")
            with patch("kata.cli.Path.glob", return_value=[]):
                result = cli._pick_task()
        assert result == "untitled"

    @patch("kata.cli._detect_task_from_branch")
    @patch("kata.cli.sys.stdin")
    def test_pick_task_branch_matches_existing(self, mock_stdin, mock_branch) -> None:
        mock_stdin.isatty.return_value = True
        mock_branch.return_value = "my-branch"
        # Cria um mock de Path que retorna arquivos
        from pathlib import Path

        fake_path = MagicMock()
        fake_path.stem = "my-branch"
        with patch("kata.cli._kata_dir") as mock_kata_dir:
            mock_kata_dir.return_value = Path("/tmp/.kata")
            with patch.object(Path, "glob", return_value=[fake_path]):
                result = cli._pick_task()
        assert result == "my-branch"


class TestJsonFallback:
    """Testa serialização/deserialização com JSON (fallback quando yaml indisponível)."""

    def test_serialize_without_yaml(self, monkeypatch) -> None:
        monkeypatch.setattr("kata.cli._HAS_YAML", False)
        data = {"task": "json-test", "status": "draft"}
        text = cli._serialize(data)
        assert '"task"' in text
        assert '"json-test"' in text

    def test_deserialize_without_yaml(self, monkeypatch) -> None:
        monkeypatch.setattr("kata.cli._HAS_YAML", False)
        import json

        text = json.dumps({"task": "json-test", "status": "draft"})
        result = cli._deserialize(text)
        assert result["task"] == "json-test"

    def test_ext_without_yaml(self, monkeypatch) -> None:
        monkeypatch.setattr("kata.cli._HAS_YAML", False)
        assert cli._ext() == ".json"


class TestChangedPathsDelegaAoVerify:
    """B5: o CLI não tem implementação própria da lista de arquivos.

    Duas implementações (árvore de trabalho no CLI, `base..approved_commit` no
    judge) faziam uma tarefa retomada depois do commit ser declarada numa
    janela e auditada em outra.
    """

    @patch("kata.cli.changed_files", return_value=["so-um.py"])
    def test_changed_paths_chama_verify(self, mock_changed) -> None:
        assert cli._changed_paths() == ["so-um.py"]
        mock_changed.assert_called_once_with()

    def test_mesma_janela_que_o_judge(self, repo_git, tmp_path, monkeypatch) -> None:
        from kata.judge import _changed_files

        monkeypatch.chdir(tmp_path)
        (tmp_path / "README.md").write_text("modificado\n", encoding="utf-8")
        (tmp_path / "novo.py").write_text("x = 1\n", encoding="utf-8")

        assert sorted(cli._changed_paths()) == sorted(_changed_files())


class TestChangedPathsSeesUntracked:
    """Repo git de verdade: o defeito era o comando que nunca era chamado."""

    def test_untracked_survives_a_modified_file(self, repo_git, tmp_path, monkeypatch) -> None:
        """Untracked era o terceiro fallback, então bastava um arquivo
        modificado para os arquivos novos sumirem da lista."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "README.md").write_text("modificado\n", encoding="utf-8")
        (tmp_path / "novo.py").write_text("x = 1\n", encoding="utf-8")

        assert sorted(cli._changed_paths()) == ["README.md", "novo.py"]

    def test_untracked_debris_is_reported(self, repo_git, tmp_path, monkeypatch) -> None:
        """Detrito recém-criado e ainda não adicionado ao índice é o caso
        mais comum, e era o único invisível."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / "README.md").write_text("modificado\n", encoding="utf-8")
        (tmp_path / "saida.tmp").write_text("lixo\n", encoding="utf-8")

        assert cli._detect_scratch_files() == ["saida.tmp"]

    def test_no_duplicates_when_nothing_is_untracked(self, repo_git, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "README.md").write_text("modificado\n", encoding="utf-8")

        assert cli._changed_paths() == ["README.md"]


class TestIsInvalidTaskName:
    """Regra de nome de tarefa — guarda de path traversal e de nomes que
    produziriam arquivos estranhos em .kata/."""

    @pytest.mark.parametrize(
        "name",
        [
            "../../etc/passwd",  # traversal
            "a/b",  # separador POSIX
            "a\\b",  # separador Windows
            "..",
            ".",
            "",
            "   ",
            ".oculto",  # arquivo oculto
            "my task",  # viraria ".kata/my task.yaml"
            "tab\tname",
            "foo.yaml",  # viraria ".kata/foo.yaml.yaml"
            "foo.json",  # idem quando PyYAML está ausente
            "foo.yml",  # K-15: .yml é extensão de serialização aceita pelo config
            "check-only",  # K-16: colidiria com o modo --check-only
        ],
    )
    def test_rejected(self, name: str) -> None:
        assert cli._is_invalid_task_name(name) is True

    @pytest.mark.parametrize("name", ["foo.yaml", "foo.json", "foo.yml"])
    def test_extension_rejected_regardless_of_pyyaml(self, name: str, monkeypatch) -> None:
        """A regra amarrada a _ext() deixava `--init foo.yaml` passar sem
        PyYAML, criando `.kata/foo.yaml.json`. Nome de tarefa não pode depender
        de qual biblioteca está instalada. K-15: .yml também é rejeitado."""
        for has_yaml in (True, False):
            monkeypatch.setattr(cli, "_HAS_YAML", has_yaml)
            assert cli._is_invalid_task_name(name) is True

    @pytest.mark.parametrize(
        "name",
        ["fix-bug", "feature-123", "bug_fix", "v1.2-hotfix", "correção-de-bug"],
    )
    def test_accepted(self, name: str) -> None:
        assert cli._is_invalid_task_name(name) is False

    def test_validate_exits_on_invalid_name(self, capsys) -> None:
        with pytest.raises(SystemExit) as exc:
            cli._validate_task_name("../escape")
        assert exc.value.code == 1
        assert "inválido" in capsys.readouterr().out


class TestRunHelper:
    """Testa _run com kwargs."""

    @patch("kata.cli.subprocess.run")
    def test_run_passes_kwargs(self, mock_run) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        )
        cli._run_git(["echo", "test"], check=True)
        # Verifica que check=True foi passado como kwarg
        call_kwargs = mock_run.call_args[1]
        assert call_kwargs.get("check") is True

    @patch("kata.cli.subprocess.run")
    def test_run_basic_command(self, mock_run) -> None:
        mock_run.return_value = subprocess.CompletedProcess(
            args=["echo", "test"], returncode=0, stdout="test\n", stderr=""
        )
        result = cli._run_git(["echo", "test"])
        assert result.returncode == 0

    @patch("kata.cli.subprocess.run")
    def test_run_overrides_defaults_without_collision(self, mock_run) -> None:
        """Passar capture_output/cwd/text via kwargs sobrescreve defaults sem TypeError."""
        from pathlib import Path

        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="", stderr=""
        )
        custom_cwd = Path("/tmp/custom")
        cli._run_git(["echo", "test"], capture_output=False, text=False, cwd=custom_cwd)
        call_kwargs = mock_run.call_args[1]
        # Defaults sobrescritos pelos valores do caller
        assert call_kwargs.get("capture_output") is False
        assert call_kwargs.get("text") is False
        assert call_kwargs.get("cwd") == custom_cwd


@patch("kata.verify.untracked_files", return_value=[])
class TestStepSurgicalNoFiles:
    """Testa _step_surgical sem arquivos alterados."""

    @patch("kata.verify._run")
    @patch("kata.cli.sys.stdin")
    def test_surgical_no_files_no_staged(self, mock_stdin, mock_run, mock_untracked) -> None:
        mock_stdin.isatty.return_value = True
        mock_run.side_effect = [
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
            subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr=""),
        ]
        data: dict = {}
        result = cli._step_surgical("task", data)
        assert result["surgical"]["files"] == []
        assert result["surgical"]["removed_imports_clean"] is True


class TestHeadlessNaoEnvenenaATarefa:
    """Um ciclo sem tty preenche FIT, THINK e INTENT com defaults. Enquanto isso
    gravava `answered: True`, o guard no topo de cada fase as saltava para
    sempre — inclusive num ciclo interativo posterior na mesma tarefa. Nenhum
    teste cobria a sequência headless → interativo; dois testes fixavam
    justamente o comportamento defeituoso."""

    def _ciclo_headless(self) -> dict:
        data: dict = {"task": "t", "status": "draft"}
        with patch("kata.cli.sys.stdin") as stdin:
            stdin.isatty.return_value = False
            data = cli._step_fit("t", data)
            data = cli._step_think("t", data)
            data = cli._step_intent("t", data)
        return data

    def test_headless_nao_marca_como_respondido(self) -> None:
        data = self._ciclo_headless()
        for fase in ("fit", "think", "intent"):
            assert data[fase]["answered"] is False, fase
            assert data[fase]["skipped"] is True, fase

    def test_ciclo_interativo_posterior_ainda_pergunta(self, capsys) -> None:
        data = self._ciclo_headless()
        capsys.readouterr()

        with patch("kata.cli.sys.stdin") as stdin, patch("kata.cli.input", return_value="resposta"):
            stdin.isatty.return_value = True
            depois = cli._step_think("t", dict(data))
        saida = capsys.readouterr().out

        assert "já respondido" not in saida
        assert depois["think"]["problem"] == "resposta"
        assert depois["think"]["answered"] is True

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_relatorio_declara_as_fases_puladas(self, mock_scratch, capsys) -> None:
        """Corrigir o mecanismo não basta: uma tarefa que rodou headless e foi
        aprovada seguia com THINK vazio e o relatório não dizia nada."""
        data = self._ciclo_headless()
        capsys.readouterr()
        data["status"] = "approved"
        data["verify"] = {
            "ruff_clean": True,
            "tests_pass": True,
            "coverage_pass": True,
            "coverage_pct": 91.0,
        }
        data["artifact"] = {}

        cli._step_report("t", data)
        saida = capsys.readouterr().out

        assert "Caveats" in saida
        assert "FIT, THINK, INTENT" in saida
        assert "ninguém respondeu" in saida


class TestStepIntent:
    """Testa _step_intent em modos interativo e não-interativo."""

    @patch("kata.cli.sys.stdin")
    def test_intent_non_tty_marks_skipped_not_answered(self, mock_stdin) -> None:
        """Mesma razão de test_step_think_non_tty_marks_skipped_not_answered."""
        mock_stdin.isatty.return_value = False
        data: dict = {}
        result = cli._step_intent("task", data)
        assert result["intent"]["answered"] is False
        assert result["intent"]["skipped"] is True
        assert result["intent"]["all_agree"] is True
        assert result["intent"]["code_does"] == ""

    def test_intent_already_answered(self, capsys) -> None:
        data: dict = {"intent": {"answered": True, "code_does": "func X"}}
        result = cli._step_intent("task", data)
        assert result["intent"]["code_does"] == "func X"
        assert "já respondido" in capsys.readouterr().out

    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_intent_interactive_all_agree(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        mock_input.side_effect = [
            "parse_date retorna datetime naive",
            "datetime com timezone UTC",
            "README: preservar fuso",
            "",
        ]
        with patch("kata.cli._confirm", return_value=True):
            data: dict = {}
            result = cli._step_intent("task", data)
        assert result["intent"]["code_does"] == "parse_date retorna datetime naive"
        assert result["intent"]["check_expects"] == "datetime com timezone UTC"
        assert result["intent"]["spec_says"] == "README: preservar fuso"
        assert result["intent"]["all_agree"] is True

    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_intent_interactive_conflict(self, mock_stdin, mock_input) -> None:
        mock_stdin.isatty.return_value = True
        mock_input.side_effect = [
            "func X retorna int",
            "func X retorna str",
            "func X retorna int",
            "spec ganha, teste errado",
        ]
        with patch("kata.cli._confirm", return_value=False):
            data: dict = {}
            result = cli._step_intent("task", data)
        assert result["intent"]["all_agree"] is False
        assert "spec ganha" in result["intent"]["conflict_resolution"]


class TestStepArtifact:
    """Testa _step_artifact em modos interativo e não-interativo."""

    @patch("kata.cli.sys.stdin")
    def test_artifact_non_tty_all_present(self, mock_stdin) -> None:
        mock_stdin.isatty.return_value = False
        data: dict = {
            "intent": {"answered": True, "code_does": "func X"},
            "verify": {"tests_pass": True},
            "surgical": {"files": [{"path": "src/app.py", "necessary": True}]},
        }
        result = cli._step_artifact("task", data)
        assert result["artifact"]["intent_owed"] is True
        assert result["artifact"]["intent_present"] is True

    @patch("kata.cli.sys.stdin")
    def test_artifact_non_tty_missing_intent(self, mock_stdin) -> None:
        mock_stdin.isatty.return_value = False
        data: dict = {
            "verify": {"tests_pass": True},
            "surgical": {"files": [{"path": "src/app.py", "necessary": True}]},
        }
        result = cli._step_artifact("task", data)
        assert result["artifact"]["intent_owed"] is True
        assert result["artifact"]["intent_present"] is False

    @patch("kata.cli._changed_paths", return_value=[])
    @patch("kata.cli.sys.stdin")
    def test_artifact_non_tty_no_intent_needed(self, mock_stdin, mock_changed) -> None:
        """Sem arquivo de código alterado, INTENT não é devida."""
        mock_stdin.isatty.return_value = False
        data: dict = {"intent": {}}
        result = cli._step_artifact("task", data)
        assert result["artifact"]["intent_owed"] is False

    @patch("kata.cli.sys.stdin")
    def test_artifact_docs_only_change_owes_no_intent(self, mock_stdin) -> None:
        """Mudança só de documentação não tem "o que o código FAZ" a declarar.
        Antes, bastava VERIFY ter rodado para INTENT ser cobrada."""
        mock_stdin.isatty.return_value = False
        data: dict = {
            "verify": {"tests_pass": True, "coverage_pass": True},
            "surgical": {
                "files": [
                    {"path": "README.md", "necessary": True},
                    {"path": "docs/guide.rst", "necessary": True},
                ]
            },
        }
        result = cli._step_artifact("task", data)
        assert result["artifact"]["intent_owed"] is False

    @patch("kata.cli._detect_auth_owed", return_value=True)
    @patch("kata.cli.sys.stdin")
    def test_artifact_auth_requires_quote_for_real_line(self, mock_stdin, mock_auth) -> None:
        mock_stdin.isatty.return_value = False
        data = {"auth": {"action_taken": True, "authorized": True, "quote": ""}}
        result = cli._step_artifact("task", data)
        assert result["artifact"]["auth_owed"] is True
        assert result["artifact"]["auth_present"] is False

    @patch("kata.cli._changed_paths", return_value=[])
    @patch("kata.cli.sys.stdin")
    def test_artifact_non_tty_empty_data(self, mock_stdin, mock_changed, capsys) -> None:
        mock_stdin.isatty.return_value = False
        data: dict = {}
        result = cli._step_artifact("task", data)
        assert result["artifact"]["intent_owed"] is False
        assert "Todas as linhas devidas" in capsys.readouterr().out

    @patch("kata.cli._detect_auth_owed", return_value=True)
    @patch("kata.cli._detect_pending_owed", return_value=True)
    @patch("kata.cli._detect_twins_owed", return_value=True)
    @patch("kata.cli.sys.stdin")
    def test_artifact_non_tty_missing_auth_pending_twins(
        self,
        mock_stdin,
        mock_twins,
        mock_pending,
        mock_auth,
        capsys,
    ) -> None:
        mock_stdin.isatty.return_value = False
        data: dict = {
            "intent": {"answered": True, "code_does": "func X"},
            "verify": {"tests_pass": True},
        }
        result = cli._step_artifact("task", data)
        out = capsys.readouterr().out
        assert result["artifact"]["auth_owed"] is True
        assert result["artifact"]["pending_owed"] is True
        assert result["artifact"]["twins_owed"] is True
        assert "AUTH" in out
        assert "PENDING" in out
        assert "TWINS" in out

    @patch("kata.cli._detect_auth_owed", return_value=True)
    @patch("kata.cli._detect_pending_owed", return_value=True)
    @patch("kata.cli._detect_twins_owed", return_value=True)
    @patch("kata.cli.sys.stdin")
    @patch(
        "kata.cli.input",
        side_effect=[
            "código faz X",  # INTENT code_does
            "teste espera Y",  # INTENT check_expects
            "spec diz Z",  # INTENT spec_says
            "fez deploy em prod",  # AUTH action
            'usuário disse "manda"',  # AUTH quote
            "revisar módulo Y",  # PENDING action
            "assert True",  # TWINS pattern
            "3 ocorrências",  # TWINS result
        ],
    )
    def test_artifact_tty_backfills_all_missing_lines(
        self,
        mock_input,
        mock_stdin,
        mock_twins,
        mock_pending,
        mock_auth,
    ) -> None:
        """Em modo interativo, preenche INTENT/AUTH/PENDING/TWINS ausentes via input()."""
        mock_stdin.isatty.return_value = True
        data: dict = {
            "verify": {"tests_pass": True},
            "surgical": {"files": [{"path": "src/app.py", "necessary": True}]},
        }
        result = cli._step_artifact("task", data)

        assert result["intent"] == {
            "code_does": "código faz X",
            "check_expects": "teste espera Y",
            "spec_says": "spec diz Z",
            "all_agree": True,
            "answered": True,
        }
        assert result["auth"] == {
            "action_taken": True,
            "authorized": True,
            "action": "fez deploy em prod",
            "quote": 'usuário disse "manda"',
        }
        assert result["pending"] == {"action": "revisar módulo Y", "documented": True}
        assert result["twins"] == {
            "pattern": "assert True",
            "result": "3 ocorrências",
            "searched": True,
        }

    @patch("kata.cli._detect_auth_owed", return_value=False)
    @patch("kata.cli._detect_pending_owed", return_value=False)
    @patch("kata.cli._detect_twins_owed", return_value=False)
    @patch("kata.cli.sys.stdin")
    @patch(
        "kata.cli.input",
        side_effect=[
            "código faz X",  # INTENT code_does
            "teste espera Y",  # INTENT check_expects
            "spec diz Z",  # INTENT spec_says
        ],
    )
    def test_artifact_checks_updated_after_backfill(
        self,
        mock_input,
        mock_stdin,
        mock_twins,
        mock_pending,
        mock_auth,
    ) -> None:
        """Regressão: artifact['intent_present'] deve refletir dados recém-preenchidos."""
        mock_stdin.isatty.return_value = True
        data: dict = {
            "verify": {"tests_pass": True},
            "surgical": {"files": [{"path": "src/app.py", "necessary": True}]},
        }
        result = cli._step_artifact("task", data)

        assert result["artifact"]["intent_owed"] is True
        assert result["artifact"]["intent_present"] is True
        assert result["artifact"]["auth_present"] is False
        assert result["artifact"]["pending_present"] is False
        assert result["artifact"]["twins_present"] is False


class TestMainInteractive:
    """Testa main() no modo interativo completo."""

    @patch("kata.cli._step_verify")
    @patch("kata.cli._step_surgical")
    @patch("kata.cli._step_simplify")
    @patch("kata.cli._step_think")
    @patch("kata.cli._init_task")
    @patch("kata.cli._kata_dir")
    def test_main_with_task_arg(
        self,
        mock_kata_dir,
        mock_init,
        mock_think,
        mock_simplify,
        mock_surgical,
        mock_verify,
        tmp_path,
        monkeypatch,
    ) -> None:
        """Testa main() com --task argument — modo interativo não-TTY."""

        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        monkeypatch.chdir(tmp_path)

        # Cria arquivo de tarefa
        task_file = kata_dir / "test-task.yaml"
        task_file.write_text(
            cli._serialize({"task": "test-task", "status": "draft"}),
            encoding="utf-8",
        )

        mock_think.return_value = {
            "task": "test-task",
            "status": "think-complete",
            "think": {"answered": True},
        }
        mock_simplify.return_value = {
            "task": "test-task",
            "status": "think-complete",
            "simplify": {"minimum_code": True},
        }
        mock_surgical.return_value = {
            "task": "test-task",
            "status": "think-complete",
            "surgical": {"files": []},
        }
        mock_verify.return_value = {
            "task": "test-task",
            "status": "approved",
            "done": "criterion",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "success_criteria_met": True,
            },
        }

        with patch("sys.argv", ["kata", "--task", "test-task"]):
            cli.main()

        mock_think.assert_called_once()
        mock_simplify.assert_called_once()
        mock_surgical.assert_called_once()
        mock_verify.assert_called_once()

    @patch("kata.cli._step_verify")
    @patch("kata.cli._step_surgical")
    @patch("kata.cli._step_simplify")
    @patch("kata.cli._step_think")
    @patch("kata.cli._init_task")
    @patch("kata.cli._kata_dir")
    def test_main_rejected_exits_1(
        self,
        mock_kata_dir,
        mock_init,
        mock_think,
        mock_simplify,
        mock_surgical,
        mock_verify,
        tmp_path,
        monkeypatch,
    ) -> None:
        """Testa que main() sai com código 1 se a tarefa for rejeitada."""

        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        monkeypatch.chdir(tmp_path)

        task_file = kata_dir / "bad-task.yaml"
        task_file.write_text(
            cli._serialize({"task": "bad-task", "status": "draft"}),
            encoding="utf-8",
        )

        mock_think.return_value = {"task": "bad-task", "status": "think-complete"}
        mock_simplify.return_value = {"task": "bad-task", "simplify": {}}
        mock_surgical.return_value = {"task": "bad-task", "surgical": {}}
        mock_verify.return_value = {
            "task": "bad-task",
            "status": "rejected",
            "verify": {"ruff_clean": False},
        }

        with patch("sys.argv", ["kata", "--task", "bad-task"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 1


class TestFitFieldsValidation:
    """P1-2: valores fora do enum não podem virar default silencioso."""

    def test_empty_and_legacy_fit_are_valid(self) -> None:
        assert cli._validate_fit_fields({}) == []
        assert cli._validate_fit_fields({"fit": {"trivial": True}}) == []

    @pytest.mark.parametrize(
        ("fit", "trecho"),
        [
            ({"quality_bar": "qualquer"}, "fit.quality_bar"),
            ({"task_profile": {"kind": "chore"}}, "fit.task_profile.kind"),
            ({"task_profile": {"coupling": "repo"}}, "fit.task_profile.coupling"),
            ({"cycle": "fast"}, "fit.cycle"),
            ({"change": {"band": "Z"}}, "fit.change.band"),
            ({"project": {"profile": "XXL"}}, "fit.project.profile"),
        ],
    )
    def test_invalid_value_is_named(self, fit: dict, trecho: str) -> None:
        errors = cli._validate_fit_fields({"fit": fit})
        assert any(trecho in error for error in errors)

    def test_full_valid_profile_is_accepted(self) -> None:
        data = {
            "fit": {
                "task_profile": {
                    "kind": "bugfix",
                    "domain": "coding",
                    "novelty": "high",
                    "coupling": "service",
                    "criticality": "critical",
                },
                "quality_bar": "gate+judge",
                "confidence": "low",
                "verification_depth": "adversarial",
                "cycle": "full",
                "recommended_cycle": "full",
                "phase_set": [
                    "fit",
                    "think",
                    "simplify",
                    "intent",
                    "surgical",
                    "verify",
                    "twins",
                    "artifact",
                    "report",
                ],
                "change": {"band": "M", "risk_flags": ["auth"]},
                "project": {"profile": "L", "verification": "full"},
            }
        }
        assert cli._validate_fit_fields(data) == []

    @pytest.mark.parametrize(
        "phase_set",
        [
            ["fit", "verify"],
            ["fit", "think", "declare", "verify", "report"],
            ["fit", "think", "simplify", "intent", "surgical", "declare", "verify", "report"],
            ["fit", "think", "verify", "report", "judge", "artifact"],
        ],
    )
    def test_invalid_phase_set_is_named(self, phase_set: list[str]) -> None:
        errors = cli._validate_fit_fields({"fit": {"cycle": "full", "phase_set": phase_set}})
        assert errors
        assert any("phase_set" in error for error in errors)

    def test_phase_set_empty_is_legacy_compatible(self) -> None:
        assert cli._validate_fit_fields({"fit": {"cycle": "full", "phase_set": []}}) == []


class TestRecommendCycle:
    """P1-3: recomendação é dado, não auto-seleção."""

    @pytest.mark.parametrize(
        ("band", "profile", "verification", "expected"),
        [
            ("T", "M", "full", "trivial"),
            ("S", "M", "full", "agile"),
            ("M", "M", "full", "full"),
            ("L", "M", "full", "full"),
            ("L", "L", "full", "plan-first"),
            ("XL", "M", "full", "plan-first"),
            ("S", "XL", "full", "agile"),
            ("T", "XL", "full", "agile"),
            ("S", "M", "none", "plan-first"),
        ],
    )
    def test_recommends_by_band_context_and_verification(
        self, band: str, profile: str, verification: str, expected: str
    ) -> None:
        ciclo, motivo = cli._recommend_cycle(
            {"profile": profile, "verification": verification},
            {"band": band},
            [],
            True,
            "coding",
        )
        assert ciclo == expected
        assert motivo

    def test_risk_forces_full_even_for_a_trivial_diff(self) -> None:
        ciclo, motivo = cli._recommend_cycle(
            {"profile": "S", "verification": "full"},
            {"band": "T"},
            ["auth"],
            True,
            "coding",
        )
        assert ciclo == "full"
        assert "risco estrutural" in motivo

    def test_refused_triviality_recommends_agile(self) -> None:
        ciclo, _ = cli._recommend_cycle(
            {"profile": "M", "verification": "full"},
            {"band": "T"},
            [],
            False,
            "coding",
        )
        assert ciclo == "agile"


class TestStepFit:
    """Testa _step_fit em modos interativo e não-interativo."""

    @patch("kata.cli.sys.stdin")
    def test_step_fit_non_tty(self, mock_stdin) -> None:
        mock_stdin.isatty.return_value = False
        data: dict = {}
        result = cli._step_fit("task", data)
        assert result["fit"]["trivial"] is False
        assert result["fit"]["route"] == "code-loop"
        assert result["fit"]["reason"] == "rota não classificada — modo não-interativo"
        assert result["fit"]["cycle"] == ""
        assert result["fit"]["recommended_cycle"] == ""
        assert result["fit"]["trivial_kind"] == ""
        assert result["fit"]["route_policy_version"] == "1"
        assert result["fit"]["project"]["profile"] in {"S", "M", "L", "XL"}
        assert isinstance(result["fit"]["project"]["prod_files"], int)
        assert result["fit"]["change"]["band"] == ""

    def test_fit_contract_for_the_short_cycle(self) -> None:
        contract = cli._fit_contract("agile")
        assert contract["acceptance_signal"] == "verify-task"
        assert contract["verification_depth"] == "targeted"
        assert contract["phase_set"] == ["fit", "think", "declare", "verify", "report"]

    def test_step_fit_already_answered(self, capsys) -> None:
        data: dict = {"fit": {"answered": True, "trivial": True}}
        result = cli._step_fit("task", data)
        assert result["fit"]["trivial"] is True
        assert "já respondido" in capsys.readouterr().out

    def test_step_fit_secao_nao_mapa_nao_crasha(self, capsys) -> None:
        """K-11: `fit: true` em YAML à mão não pode derrubar o ciclo com
        AttributeError — a seção vira {} e o FIT re-pergunta do zero."""
        data: dict = {"fit": True}
        result = cli._step_fit("task", data)
        assert "fit" in result

    @patch("kata.cli.diff_stats_detail", return_value=(["a.py", "b.py"], 40, {}))
    @patch("kata.cli.input", side_effect=["1", "feature"])
    @patch("kata.cli.sys.stdin")
    def test_trivial_kind_some_quando_deixa_de_ser_trivial(
        self, mock_stdin, mock_input, mock_diff_stats
    ) -> None:
        """R14-9: um `trivial_kind: strict` antigo sobrevivia com trivial=False."""
        mock_stdin.isatty.return_value = True
        data: dict = {"fit": {"trivial_kind": "strict"}}
        result = cli._step_fit("task", data)
        assert result["fit"]["trivial"] is False
        assert result["fit"]["trivial_kind"] == ""

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_step_fit_interactive_code_loop(self, mock_stdin, mock_input, mock_diff_stats) -> None:
        mock_stdin.isatty.return_value = True
        mock_diff_stats.return_value = (["src/foo.py"], 3, {})
        mock_input.side_effect = ["s", "1", "bugfix simples"]
        data: dict = {}
        result = cli._step_fit("task", data)
        assert result["fit"]["trivial"] is True
        assert result["fit"]["route"] == "code-loop"
        assert result["fit"]["cycle"] == "trivial"
        assert result["fit"]["recommended_cycle"] == "trivial"
        assert result["fit"]["trivial_kind"] == "strict"
        assert result["fit"]["quality_bar"] == "observational"
        assert result["fit"]["acceptance_signal"] == "smoke"
        assert result["fit"]["verification_depth"] == "smoke"
        assert result["fit"]["phase_set"] == ["fit", "verify", "report"]
        assert result["fit"]["change"]["band"] == "T"
        assert result["fit"]["change"]["files"] == 1
        assert result["fit"]["task_profile"]["kind"] == "feature"
        assert result["fit"]["task_profile"]["domain"] == "coding"
        assert result["fit"]["task_profile"]["novelty"] == "medium"
        assert result["fit"]["task_profile"]["coupling"] == "local"
        assert result["fit"]["task_profile"]["criticality"] == "normal"
        assert result["fit"]["confidence"] == "medium"
        assert "bugfix" in result["fit"]["reason"]

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_step_fit_records_risk_flags(self, mock_stdin, mock_input, mock_diff_stats) -> None:
        mock_stdin.isatty.return_value = True
        mock_diff_stats.return_value = (["src/auth/login.py"], 3, {})
        mock_input.side_effect = ["n", "1", "auth"]
        result = cli._step_fit("task", {})
        assert result["fit"]["change"]["risk_flags"] == ["auth"]
        assert result["fit"]["change"]["band"] == "T"
        assert result["fit"]["task_profile"]["criticality"] == "high"
        assert result["fit"]["quality_bar"] == "gate+judge"
        assert result["fit"]["recommended_cycle"] == "full"
        assert "risco estrutural" in result["fit"]["recommended_reason"]

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_step_fit_interactive_plan_first(self, mock_stdin, mock_input, mock_diff_stats) -> None:
        mock_stdin.isatty.return_value = True
        mock_diff_stats.return_value = ([], 0, {})
        mock_input.side_effect = ["s", "2", "precisa de planejamento"]
        data: dict = {}
        result = cli._step_fit("task", data)
        assert result["fit"]["trivial"] is True
        assert result["fit"]["route"] == "plan-first"
        assert result["fit"]["cycle"] == "plan-first"
        assert result["fit"]["recommended_cycle"] == "trivial"
        assert result["fit"]["recommended_reason"]
        assert result["fit"]["acceptance_signal"] == "none"
        assert result["fit"]["verification_depth"] == "none"
        assert result["fit"]["phase_set"] == ["fit", "think"]

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_step_fit_trivial_recusado_mantem_gates(
        self, mock_stdin, mock_input, mock_diff_stats, capsys
    ) -> None:
        """K-25: usuário recusa a trivialidade (responde 'n') — os gates
        completos são mantidos por segurança (ramo 504-506)."""
        mock_stdin.isatty.return_value = True
        mock_diff_stats.return_value = (["src/foo.py"], 3, {})
        mock_input.side_effect = ["n", "1", "não é tão trivial"]
        result = cli._step_fit("task", {})
        assert result["fit"]["trivial"] is False
        assert result["fit"]["cycle"] == "full"
        assert result["fit"]["acceptance_signal"] == "verify-task"
        assert result["fit"]["verification_depth"] == "full"
        assert "surgical" in result["fit"]["phase_set"]
        assert "gates completos" in capsys.readouterr().out

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_rota_invalida_repergunta_e_aceita_a_segunda(
        self, mock_stdin, mock_input, mock_diff_stats
    ) -> None:
        """B7: digitar '9' não pode cair calado em code-loop."""
        mock_stdin.isatty.return_value = True
        mock_diff_stats.return_value = ([], 0, {})
        mock_input.side_effect = ["s", "9", "3", "diagnóstico"]

        result = cli._step_fit("task", {})

        assert result["fit"]["route"] == "question"
        assert result["fit"]["reason"] == "diagnóstico"

    @patch("kata.cli.diff_stats_detail")
    @patch("kata.cli.input")
    @patch("kata.cli.sys.stdin")
    def test_rota_invalida_duas_vezes_vira_inference(
        self, mock_stdin, mock_input, mock_diff_stats, capsys
    ) -> None:
        """Persistindo o erro, registra o que de fato houve: inferência."""
        mock_stdin.isatty.return_value = True
        mock_diff_stats.return_value = ([], 0, {})
        mock_input.side_effect = ["s", "9", "abc"]

        result = cli._step_fit("task", {})

        assert result["fit"]["route"] == "inference"
        assert "não reconhecida" in result["fit"]["reason"]
        assert "não reconhecida" in capsys.readouterr().out


class TestMainPlanMode:
    """Testa main() no modo --plan."""

    @patch("kata.cli._step_think")
    @patch("kata.cli._init_task")
    @patch("kata.cli._kata_dir")
    def test_plan_mode_creates_and_stops(
        self, mock_kata_dir, mock_init, mock_think, tmp_path, monkeypatch
    ) -> None:
        """--plan cria task, executa FIT + THINK, salva e para."""
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        monkeypatch.chdir(tmp_path)

        mock_think.return_value = {
            "task": "plan-task",
            "status": "think-complete",
            "think": {"answered": True},
        }

        with patch("sys.argv", ["kata", "--plan", "--task", "plan-task"]):
            cli.main()

        mock_init.assert_called_once_with("plan-task")
        mock_think.assert_called_once()

        # Verifica que o arquivo foi salvo
        ext = cli._ext()
        plan_file = kata_dir / f"plan-task{ext}"
        assert plan_file.exists()

    @patch("kata.cli._pick_task")
    @patch("kata.cli._step_think")
    @patch("kata.cli._init_task")
    @patch("kata.cli._kata_dir")
    def test_plan_mode_without_task_arg(
        self, mock_kata_dir, mock_init, mock_think, mock_pick, tmp_path, monkeypatch
    ) -> None:
        """--plan sem --task usa _pick_task."""
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        monkeypatch.chdir(tmp_path)

        mock_pick.return_value = "auto-plan"
        mock_think.return_value = {
            "task": "auto-plan",
            "status": "think-complete",
            "think": {"answered": True},
        }

        with patch("sys.argv", ["kata", "--plan"]):
            cli.main()

        mock_pick.assert_called_once()
        mock_init.assert_called_once_with("auto-plan")
        mock_think.assert_called_once()


class TestMainPlanCheckOnlyConflict:
    """Testa que --plan e --check-only são mutuamente exclusivos."""

    def test_plan_and_check_only_conflict(self) -> None:
        with patch("sys.argv", ["kata", "--plan", "--check-only"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 2  # parser.error exit code

    def test_init_and_judge_conflict(self) -> None:
        """K-17: --init com --judge era descartado em silêncio (o branch do
        --init roda primeiro) — `--init foo --judge` parecia julgar e ganhava
        um init. Agora é erro nomeado."""
        with patch("sys.argv", ["kata", "--init", "foo", "--judge"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 2

    def test_init_and_report_conflict(self) -> None:
        with patch("sys.argv", ["kata", "--init", "foo", "--report"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 2

    def test_init_and_plan_conflict(self) -> None:
        with patch("sys.argv", ["kata", "--init", "foo", "--plan"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 2

    def test_init_and_check_only_conflict(self) -> None:
        with patch("sys.argv", ["kata", "--init", "foo", "--check-only"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 2

    def test_task_and_check_only_conflict(self) -> None:
        with patch("sys.argv", ["kata", "--task", "foo", "--check-only"]):
            try:
                cli.main()
            except SystemExit as e:
                assert e.code == 2


class TestMainRouteHandling:
    """Testa que main() respeita fit.route e fit.trivial."""

    def _setup_task_file(self, kata_dir: Path) -> None:
        task_file = kata_dir / "route-task.yaml"
        task_file.write_text("task: route-task\nstatus: draft\n", encoding="utf-8")

    @patch("kata.cli._step_report")
    @patch("kata.cli._step_artifact")
    @patch("kata.cli._step_verify")
    @patch("kata.cli._step_surgical")
    @patch("kata.cli._step_intent")
    @patch("kata.cli._step_simplify")
    @patch("kata.cli._step_think")
    @patch("kata.cli._step_fit")
    @patch("kata.cli._init_task")
    @patch("kata.cli._kata_dir")
    def test_question_route_stops_after_think(
        self,
        mock_kata_dir,
        mock_init,
        mock_fit,
        mock_think,
        mock_simplify,
        mock_intent,
        mock_surgical,
        mock_verify,
        mock_artifact,
        mock_report,
        tmp_path,
        monkeypatch,
    ) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        monkeypatch.chdir(tmp_path)
        self._setup_task_file(kata_dir)

        mock_fit.return_value = {
            "task": "route-task",
            "fit": {"route": "question", "trivial": False},
        }
        mock_think.return_value = {
            "task": "route-task",
            "fit": {"route": "question", "trivial": False},
            "think": {"answered": True},
        }

        with patch("sys.argv", ["kata", "--task", "route-task"]):
            cli.main()

        mock_think.assert_called_once()
        mock_simplify.assert_not_called()
        mock_intent.assert_not_called()
        mock_surgical.assert_not_called()
        mock_verify.assert_not_called()
        mock_artifact.assert_not_called()
        mock_report.assert_not_called()

    @patch("kata.cli._step_report")
    @patch("kata.cli._step_artifact")
    @patch("kata.cli._step_verify")
    @patch("kata.cli._step_twin")
    @patch("kata.cli._step_surgical")
    @patch("kata.cli._step_intent")
    @patch("kata.cli._step_simplify")
    @patch("kata.cli._step_think")
    @patch("kata.cli._step_fit")
    @patch("kata.cli._init_task")
    @patch("kata.cli._kata_dir")
    def test_trivial_route_skips_simplify_intent_surgical_twin(
        self,
        mock_kata_dir,
        mock_init,
        mock_fit,
        mock_think,
        mock_simplify,
        mock_intent,
        mock_surgical,
        mock_twin,
        mock_verify,
        mock_artifact,
        mock_report,
        tmp_path,
        monkeypatch,
    ) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        monkeypatch.chdir(tmp_path)
        self._setup_task_file(kata_dir)

        mock_fit.return_value = {
            "task": "route-task",
            "fit": {"route": "code-loop", "trivial": True},
        }
        mock_think.return_value = {
            "task": "route-task",
            "fit": {"route": "code-loop", "trivial": True},
            "think": {"answered": True},
        }
        mock_verify.return_value = {
            "task": "route-task",
            "status": "approved",
            "done": "criterion",
            "verify": {"ruff_clean": True, "success_criteria_met": True},
        }
        mock_artifact.return_value = {
            "task": "route-task",
            "status": "approved",
            "done": "criterion",
            "verify": {"ruff_clean": True, "success_criteria_met": True},
            "artifact": {},
        }

        with patch("sys.argv", ["kata", "--task", "route-task"]):
            cli.main()

        mock_simplify.assert_not_called()
        mock_intent.assert_not_called()
        mock_surgical.assert_not_called()
        mock_twin.assert_not_called()
        mock_verify.assert_called_once()
        mock_artifact.assert_called_once()
        mock_report.assert_called_once()


class TestMainInteractiveNoTaskArg:
    """Testa main() sem --task — usa _pick_task (modo não-TTY)."""

    @patch("kata.cli._step_verify")
    @patch("kata.cli._step_surgical")
    @patch("kata.cli._step_simplify")
    @patch("kata.cli._step_think")
    @patch("kata.cli._pick_task")
    @patch("kata.cli._init_task")
    @patch("kata.cli._kata_dir")
    def test_main_uses_pick_task_when_no_arg(
        self,
        mock_kata_dir,
        mock_init,
        mock_pick,
        mock_think,
        mock_simplify,
        mock_surgical,
        mock_verify,
        tmp_path,
        monkeypatch,
    ) -> None:

        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        monkeypatch.chdir(tmp_path)

        # _pick_task retorna "auto-task"
        mock_pick.return_value = "auto-task"

        # Arquivo não existe, então _init_task será chamado
        mock_think.return_value = {
            "task": "auto-task",
            "status": "think-complete",
            "think": {"answered": True},
        }
        mock_simplify.return_value = {
            "task": "auto-task",
            "status": "think-complete",
            "simplify": {"minimum_code": True},
        }
        mock_surgical.return_value = {
            "task": "auto-task",
            "status": "think-complete",
            "surgical": {"files": []},
        }
        mock_verify.return_value = {
            "task": "auto-task",
            "status": "approved",
            "done": "criterion",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "success_criteria_met": True,
            },
        }

        with patch("sys.argv", ["kata"]):
            cli.main()

        mock_pick.assert_called_once()
        mock_init.assert_called_once_with("auto-task")


class TestPickTaskInteractiveMenu:
    """Testa _pick_task com menu interativo de tarefas existentes."""

    @patch("kata.cli.input", return_value="1")
    @patch("kata.cli._detect_task_from_branch", return_value=None)
    @patch("kata.cli.sys.stdin")
    def test_pick_task_menu_numeric_choice(self, mock_stdin, mock_branch, mock_input) -> None:
        from pathlib import Path

        mock_stdin.isatty.return_value = True
        fake_path_1 = MagicMock()
        fake_path_1.stem = "alpha"
        fake_path_2 = MagicMock()
        fake_path_2.stem = "beta"

        with patch("kata.cli._kata_dir") as mock_kata_dir:
            mock_kata_dir.return_value = Path("/tmp/.kata")
            with patch.object(Path, "glob", return_value=[fake_path_1, fake_path_2]):
                result = cli._pick_task()
        assert result == "alpha"

    @patch("kata.cli.input", return_value="beta")
    @patch("kata.cli._detect_task_from_branch", return_value=None)
    @patch("kata.cli.sys.stdin")
    def test_pick_task_menu_name_choice(self, mock_stdin, mock_branch, mock_input) -> None:
        from pathlib import Path

        mock_stdin.isatty.return_value = True
        fake_path = MagicMock()
        fake_path.stem = "beta"

        with patch("kata.cli._kata_dir") as mock_kata_dir:
            mock_kata_dir.return_value = Path("/tmp/.kata")
            with patch.object(Path, "glob", return_value=[fake_path]):
                result = cli._pick_task()
        assert result == "beta"


class TestMainJudge:
    """Testa o modo --judge (adversarial verification)."""

    @patch("kata.cli.judge_task")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_recusa_task_nao_aprovada(
        self, mock_kata_dir, mock_path, mock_deserialize, mock_judge, tmp_path, monkeypatch, capsys
    ) -> None:
        """M1: a skill manda julgar só `approved`; o CLI não verificava e
        emitia veredito para tarefa em andamento, dando a um `--judge` de CI
        a aparência de auditoria de trabalho concluído."""
        monkeypatch.chdir(tmp_path)
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "t.yaml"
        task_file.write_text("task: t\n", encoding="utf-8")
        mock_path.return_value = task_file
        mock_deserialize.return_value = {"task": "t", "status": "draft"}

        with patch("sys.argv", ["kata", "--task", "t", "--judge"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        assert exc.value.code == 1
        mock_judge.assert_not_called()
        assert "só tarefa concluída" in capsys.readouterr().out

    @pytest.mark.parametrize(
        ("veredito", "codigo"),
        [("VERIFIED", 0), ("VERIFIED WITH CAVEATS", 1), ("UNVERIFIABLE", 1), ("REFUTED", 1)],
    )
    def test_require_verified(self, tmp_path, monkeypatch, capsys, veredito, codigo) -> None:
        from kata.judge import JudgeResult

        monkeypatch.chdir(tmp_path)
        cli._save_task(cli._task_path("t"), {"task": "t", "status": "approved"})
        with (
            patch("sys.argv", ["kata", "--judge", "--task", "t", "--require-verified"]),
            patch("kata.cli.judge_task", return_value=JudgeResult(verdict=veredito)),
            pytest.raises(SystemExit) as exc,
        ):
            cli.main()

        assert exc.value.code == codigo
        out = capsys.readouterr().out
        assert f"KATA JUDGE — {veredito}" in out
        assert ("--require-verified exige VERIFIED" in out) is (codigo == 1)

    def test_require_verified_sem_judge_e_erro_de_argumento(self, capsys) -> None:
        with (
            patch("sys.argv", ["kata", "--check-only", "--require-verified"]),
            pytest.raises(SystemExit) as exc,
        ):
            cli.main()
        assert exc.value.code == 2
        assert "--require-verified só vale com --judge" in capsys.readouterr().err

    def test_resolve_trusted_base_exige_merge_base_com_o_head(self, repo_git, monkeypatch) -> None:
        """A ref resolver não basta: quem define o piso é o merge-base. Num
        clone raso, ou numa história sem ancestral comum, o merge-base falha e
        o juiz cairia de volta na janela do YAML."""
        monkeypatch.chdir(repo_git)
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        subprocess.run(["git", "branch", "alvo"], check=True)
        assert cli._resolve_trusted_base("alvo") == head

        subprocess.run(["git", "checkout", "-q", "--orphan", "orfao"], check=True)
        (repo_git / "o.txt").write_text("o\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], check=True)
        subprocess.run(["git", "commit", "-q", "-m", "orfao"], check=True)
        assert cli._resolve_trusted_base("alvo") is None

    def test_trusted_base_sem_judge_e_erro_de_argumento(self) -> None:
        """--trusted-base só define a janela do JUDGE; fora dele seria
        ignorado em silêncio, e quem o passou acharia que o gate o usou."""
        with patch("sys.argv", ["kata", "--check-only", "--trusted-base", "main"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2

    @patch("kata.cli.judge_task")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_trusted_base_irresolvel_sai_1_sem_julgar(
        self, mock_kata_dir, mock_path, mock_deserialize, mock_judge, tmp_path, monkeypatch
    ) -> None:
        """No CI, uma base confiável errada não pode cair de volta na janela do
        YAML — é justamente a janela que o agente controla. Sai 1 sem julgar."""
        monkeypatch.chdir(tmp_path)
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "t.yaml"
        task_file.write_text("task: t\n", encoding="utf-8")
        mock_path.return_value = task_file
        mock_deserialize.return_value = {"task": "t", "status": "approved"}

        with patch("kata.cli._resolve_trusted_base", return_value=None):
            with patch("sys.argv", ["kata", "--task", "t", "--judge", "--trusted-base", "x"]):
                with pytest.raises(SystemExit) as exc:
                    cli.main()
        assert exc.value.code == 1
        mock_judge.assert_not_called()

    @patch("kata.cli.judge_task")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_trusted_base_e_repassada_ao_judge(
        self, mock_kata_dir, mock_path, mock_deserialize, mock_judge, tmp_path, monkeypatch
    ) -> None:
        from kata.judge import JudgeResult

        monkeypatch.chdir(tmp_path)
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "t.yaml"
        task_file.write_text("task: t\n", encoding="utf-8")
        mock_path.return_value = task_file
        mock_deserialize.return_value = {"task": "t", "status": "approved"}
        mock_judge.return_value = JudgeResult(verdict="VERIFIED")

        with patch("kata.cli._resolve_trusted_base", return_value="abc123"):
            with patch("sys.argv", ["kata", "--task", "t", "--judge", "--trusted-base", "main"]):
                with pytest.raises(SystemExit):
                    cli.main()
        assert mock_judge.call_args.kwargs["trusted_base"] == "main"

    @patch("kata.cli.judge_task")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_judge_verified(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        mock_judge,
        tmp_path,
        monkeypatch,
    ) -> None:
        from kata.judge import JudgeResult

        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "test-task.yaml"
        task_file.write_text("task: test-task\nstatus: approved\n", encoding="utf-8")
        mock_path.return_value = task_file

        mock_deserialize.return_value = {"task": "test-task", "status": "approved"}
        mock_judge.return_value = JudgeResult(
            verdict="VERIFIED",
            claims=["ruff passou"],
            re_ran_checks={"ruff": True},
        )

        with patch("sys.argv", ["kata", "--task", "test-task", "--judge"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 0

    @patch("kata.cli.judge_task")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_judge_refuted(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        mock_judge,
        tmp_path,
        monkeypatch,
    ) -> None:
        from kata.judge import JudgeFraud, JudgeResult

        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "test-task.yaml"
        task_file.write_text("task: test-task\nstatus: approved\n", encoding="utf-8")
        mock_path.return_value = task_file

        mock_deserialize.return_value = {"task": "test-task", "status": "approved"}
        mock_judge.return_value = JudgeResult(
            verdict="REFUTED",
            claims=["ruff passou"],
            frauds=[
                JudgeFraud(
                    type="false_completion",
                    severity="high",
                    description="ruff re-executado falhou",
                    evidence="realidade: falha",
                ),
            ],
            re_ran_checks={"ruff": False},
        )

        with patch("sys.argv", ["kata", "--task", "test-task", "--judge"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1

    @patch("kata.cli.judge_task")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_judge_caveats_is_not_a_failure(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        mock_judge,
        tmp_path,
        monkeypatch,
        capsys,
    ) -> None:
        """Só REFUTED é falha. Equiparar ressalva de baixa severidade a fraude
        grave leva o CI a ignorar o exit code por inútil."""
        from kata.judge import JudgeFraud, JudgeResult

        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "test-task.yaml"
        task_file.write_text("task: test-task\nstatus: approved\n", encoding="utf-8")
        mock_path.return_value = task_file

        mock_deserialize.return_value = {"task": "test-task", "status": "approved"}
        mock_judge.return_value = JudgeResult(
            verdict="VERIFIED WITH CAVEATS",
            claims=["ruff passou"],
            frauds=[
                JudgeFraud(
                    type="debris",
                    severity="low",
                    description="TODO deixado no código",
                    evidence="+ # TODO",
                ),
            ],
            re_ran_checks={"ruff": True},
        )

        with patch("sys.argv", ["kata", "--task", "test-task", "--judge"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 0
        # A re-execução mostra o papel, não a ferramenta: "✅ ruff" num
        # projeto que roda eslint é ruído para quem lê o veredito.
        assert "✅ lint" in capsys.readouterr().out

    @patch("kata.cli.judge_task")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_judge_unverifiable_e_anunciado_e_nao_e_falha(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        mock_judge,
        tmp_path,
        monkeypatch,
        capsys,
    ) -> None:
        """UNVERIFIABLE tem de aparecer na tela com os pontos cegos listados.

        O exit 0 é deliberado: o juiz não achou nada errado, só não teve
        como olhar. Reprovar aqui quebraria o --judge de todo projeto
        não-Python antes de haver alternativa a oferecer.
        """
        from kata.judge import JudgeResult

        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "test-task.yaml"
        task_file.write_text("task: test-task\nstatus: approved\n", encoding="utf-8")
        mock_path.return_value = task_file

        mock_deserialize.return_value = {"task": "test-task", "status": "approved"}
        mock_judge.return_value = JudgeResult(
            verdict="UNVERIFIABLE",
            blind_spots=["nenhuma verificação re-executada — o relatório não afirma"],
        )

        with patch("sys.argv", ["kata", "--task", "test-task", "--judge"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert "UNVERIFIABLE" in out
        assert "Pontos cegos" in out
        assert "nenhuma verificação re-executada" in out
        assert exc.value.code == 0

    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_judge_task_not_found(self, mock_kata_dir, mock_path, tmp_path, monkeypatch) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        mock_path.return_value = kata_dir / "nonexistent.yaml"

        with patch("sys.argv", ["kata", "--task", "nonexistent", "--judge"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1

    def test_judge_conflicts_with_plan(self) -> None:
        with patch("sys.argv", ["kata", "--judge", "--plan"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2

    def test_judge_conflicts_with_check_only(self) -> None:
        with patch("sys.argv", ["kata", "--judge", "--check-only"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2


class TestMainAudit:
    """Testa o modo --audit (graduação followed/skipped/faked)."""

    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_audit_clean_exits_zero(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        tmp_path,
        monkeypatch,
    ) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "test-task.yaml"
        task_file.write_text("task: test-task\nstatus: approved\n", encoding="utf-8")
        mock_path.return_value = task_file
        mock_deserialize.return_value = {
            "task": "test-task",
            "think": {"answered": True, "problem": "bug real", "skipped": False},
        }

        with patch("sys.argv", ["kata", "--task", "test-task", "--audit"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 0

    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_audit_with_faked_phase_exits_one(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        tmp_path,
        monkeypatch,
    ) -> None:
        """R7-1 como tarefa concluída: THINK 'respondido' com conteúdo vazio
        tem de derrubar o audit."""
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "test-task.yaml"
        task_file.write_text("task: test-task\nstatus: approved\n", encoding="utf-8")
        mock_path.return_value = task_file
        mock_deserialize.return_value = {
            "task": "test-task",
            "status": "approved",
            "think": {"answered": True, "problem": "", "skipped": False},
        }

        with patch("sys.argv", ["kata", "--task", "test-task", "--audit"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1

    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_audit_task_not_found(self, mock_kata_dir, mock_path, tmp_path) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        mock_path.return_value = kata_dir / "nonexistent.yaml"

        with patch("sys.argv", ["kata", "--task", "nonexistent", "--audit"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1

    @pytest.mark.parametrize(
        "flag",
        [
            ["--audit", "--plan"],
            ["--audit", "--check-only"],
            ["--audit", "--judge"],
            ["--audit", "--report"],
            ["--audit", "--init", "x"],
        ],
    )
    def test_audit_conflicts_with_other_modes(self, flag) -> None:
        with patch("sys.argv", ["kata", *flag]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2


class TestTaskFlagRejectsPathTraversal:
    """Testa que --task/--init/--judge/--report rejeitam nomes com '..'/'/'
    ponta a ponta pelo main(), não só no helper _task_path isolado."""

    def test_report_rejects_traversal(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        with patch("sys.argv", ["kata", "--task", "../escaped", "--report"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1
        assert not (tmp_path.parent / "escaped.yaml").exists()

    def test_judge_rejects_traversal(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        with patch("sys.argv", ["kata", "--task", "../../escaped", "--judge"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1

    def test_init_rejects_traversal(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        with patch("sys.argv", ["kata", "--init", "../escaped-init"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1
        assert not (tmp_path.parent / "escaped-init.yaml").exists()

    def test_config_is_reserved_for_project_configuration(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        with pytest.raises(SystemExit) as exc:
            cli._task_path("config")
        assert exc.value.code == 1


class TestHasDeployDocs:
    """Testa _has_deploy_docs — detecção de docs de deploy."""

    def test_no_readme_returns_false(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        assert cli._has_deploy_docs() is False

    def test_readme_with_deploy_keywords(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "README.md").write_text("Use docker compose to deploy", encoding="utf-8")
        assert cli._has_deploy_docs() is True

    def test_readme_without_deploy_keywords(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "README.md").write_text("Just a library", encoding="utf-8")
        assert cli._has_deploy_docs() is False

    @patch("kata.cli.Path.read_text")
    def test_read_error_returns_false(self, mock_read) -> None:
        """K-28: OSError/UnicodeDecodeError vira warning + False — o
        `except Exception` antigo engolia bugs reais; agora só as exceções
        esperadas de leitura são capturadas."""
        mock_read.side_effect = OSError("permission denied")
        assert cli._has_deploy_docs() is False


class TestDetectAuthOwed:
    """Testa _detect_auth_owed — detecção de ação irreversível."""

    def test_no_auth_data(self) -> None:
        assert cli._detect_auth_owed({}) is False

    def test_auth_data_exists(self) -> None:
        data = {"auth": {"action_taken": True}}
        assert cli._detect_auth_owed(data) is True

    def test_auth_data_not_taken(self) -> None:
        data = {"auth": {"action_taken": False}}
        assert cli._detect_auth_owed(data) is False

    def test_unpushed_local_commits_do_not_imply_auth_owed(self, repo_git, monkeypatch) -> None:
        """Commits locais não enviados são reversíveis — não devem disparar AUTH."""
        monkeypatch.chdir(repo_git)
        assert cli._detect_auth_owed({}) is False


class TestDetectPendingOwed:
    """Testa _detect_pending_owed — detecção de follow-up pendente."""

    @patch("kata.cli._has_deploy_docs", return_value=True)
    def test_approved_with_deploy_docs(self, mock_deploy) -> None:
        data = {"status": "approved"}
        assert cli._detect_pending_owed(data) is True

    @patch("kata.cli._has_deploy_docs", return_value=False)
    def test_approved_no_deploy_docs(self, mock_deploy) -> None:
        data = {"status": "approved"}
        assert cli._detect_pending_owed(data) is False

    @patch("kata.cli._has_deploy_docs", return_value=True)
    def test_not_approved(self, mock_deploy) -> None:
        data = {"status": "draft"}
        assert cli._detect_pending_owed(data) is False

    @patch("kata.cli._has_deploy_docs", return_value=False)
    def test_pending_data_exists(self, mock_deploy) -> None:
        data = {"pending": {"action": "deploy container"}}
        assert cli._detect_pending_owed(data) is True


class TestDetectTwinsOwed:
    """Testa _detect_twins_owed — detecção de defeito corrigido."""

    def test_intent_conflict(self) -> None:
        data = {"intent": {"answered": True, "all_agree": False}}
        assert cli._detect_twins_owed(data) is True

    def test_intent_all_agree(self) -> None:
        data = {"intent": {"answered": True, "all_agree": True}}
        assert cli._detect_twins_owed(data) is False

    def test_twins_data_exists(self) -> None:
        data = {"twins": {"pattern": "parse_date"}}
        assert cli._detect_twins_owed(data) is True

    def test_no_intent(self) -> None:
        assert cli._detect_twins_owed({}) is False

    def test_intent_not_answered(self) -> None:
        data = {"intent": {"answered": False, "all_agree": False}}
        assert cli._detect_twins_owed(data) is False

    def test_verify_passed_alone_does_not_trigger(self) -> None:
        """Passar nas verificações é o estado normal de uma tarefa concluída,
        não evidência de defeito corrigido. Enquanto isso bastava, TWINS era
        devida em toda tarefa aprovada e o gate virava ruído."""
        data = {"verify": {"tests_pass": True, "coverage_pass": True}}
        assert cli._detect_twins_owed(data) is False

    def test_verify_partial_does_not_trigger(self) -> None:
        data = {"verify": {"tests_pass": True, "coverage_pass": False}}
        assert cli._detect_twins_owed(data) is False

    def test_declared_defect_fix_triggers(self) -> None:
        data = {"twins": {"defect_fixed": True}}
        assert cli._detect_twins_owed(data) is True

    def test_declined_defect_fix_does_not_trigger(self) -> None:
        data = {
            "verify": {"tests_pass": True, "coverage_pass": True},
            "twins": {"defect_fixed": False, "searched": False},
        }
        assert cli._detect_twins_owed(data) is False

    def test_verify_none_does_not_trigger(self) -> None:
        data = {}
        assert cli._detect_twins_owed(data) is False


class TestFormatLines:
    """Testa formatação das linhas INTENT/AUTH/PENDING/TWINS."""

    def test_intent_line_full(self) -> None:
        intent = {
            "code_does": "retorna None",
            "check_expects": "retorna str",
            "spec_says": "retorna int",
        }
        line = cli._format_intent_line(intent)
        assert "INTENT:" in line
        assert "retorna None" in line
        assert "retorna str" in line
        assert "retorna int" in line

    def test_intent_line_empty(self) -> None:
        assert cli._format_intent_line({}) == ""

    def test_auth_line_full(self) -> None:
        auth = {"authorized": True, "quote": "pode fazer deploy"}
        line = cli._format_auth_line(auth)
        assert "AUTH:" in line
        assert "pode fazer deploy" in line

    def test_auth_line_not_authorized(self) -> None:
        assert cli._format_auth_line({"authorized": False}) == ""
        assert cli._format_auth_line({}) == ""

    def test_pending_line_full(self) -> None:
        pending = {"documented": True, "action": "push to staging"}
        line = cli._format_pending_line(pending)
        assert "PENDING:" in line
        assert "push to staging" in line

    def test_pending_line_not_documented(self) -> None:
        assert cli._format_pending_line({}) == ""

    def test_twins_line_full(self) -> None:
        twins = {"searched": True, "pattern": "parse_date", "result": "3 other files"}
        line = cli._format_twins_line(twins)
        assert "TWINS:" in line
        assert "parse_date" in line
        assert "3 other files" in line

    def test_twins_line_not_searched(self) -> None:
        assert cli._format_twins_line({}) == ""

    def test_twins_line_no_result(self) -> None:
        twins = {"searched": True, "pattern": "bug_pattern"}
        line = cli._format_twins_line(twins)
        assert "none" in line

    def test_twins_line_with_counts(self) -> None:
        twins = {
            "searched": True,
            "pattern": "parse_date",
            "result": "3 file(s), 5 occurrence(s)",
            "files_count": 3,
            "matches_count": 5,
        }
        line = cli._format_twins_line(twins)
        assert "3 file(s)" in line
        assert "5 occurrence(s)" in line
        assert "parse_date" in line

    def test_twins_line_zero_files_omits_detail(self) -> None:
        twins = {"searched": True, "pattern": "bug_pattern", "result": ""}
        line = cli._format_twins_line(twins)
        assert "TWINS:" in line
        assert "file(s)" not in line
        assert "occurrence(s)" not in line


@patch("kata.verify.untracked_files", return_value=[])
class TestDetectScratch:
    """Testa _detect_scratch_files.

    untracked_files é mockado no nível da classe: _detect_scratch_files passa
    por _changed_paths, que consulta o git de verdade. Sem isso os testes
    passariam ou falhariam conforme o que houvesse untracked na árvore de
    quem roda.
    """

    @patch("kata.cli._run_git")
    def test_no_diff(self, mock_run, mock_untracked) -> None:
        mock_run.return_value.stdout = ""
        assert cli._detect_scratch_files() == []

    @patch("kata.verify._run")
    def test_scratch_file_detected(self, mock_run, mock_untracked) -> None:
        mock_run.return_value.stdout = "file.tmp\nscratch/data.txt\n"
        files = cli._detect_scratch_files()
        assert len(files) == 2

    @patch("kata.cli._run_git")
    def test_normal_files_ignored(self, mock_run, mock_untracked) -> None:
        mock_run.return_value.stdout = "src/main.py\ntests/test_foo.py\n"
        assert cli._detect_scratch_files() == []

    @patch("kata.cli._run_git")
    def test_temp_substring_is_not_debris(self, mock_run, mock_untracked) -> None:
        """Regressão: a regra do CLI casava a substring "temp" e marcava
        templates/, temperature.py e attempt_parser.py como detrito. O CLI
        agora usa a mesma regra do JUDGE (is_debris_file)."""
        mock_run.return_value.stdout = (
            "templates/email.html\nsrc/temperature.py\nattempt_parser.py\ncontemporary_utils.py\n"
        )
        assert cli._detect_scratch_files() == []

    @patch("kata.verify._run")
    def test_real_debris_still_detected_alongside_temp_substrings(
        self, mock_run, mock_untracked
    ) -> None:
        mock_run.return_value.stdout = "templates/email.html\nout.tmp\n"
        assert cli._detect_scratch_files() == ["out.tmp"]


class TestStepReport:
    """Testa _step_report — formato e conteúdo do relatório outcome-first."""

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_approved_report(self, mock_scratch, capsys) -> None:
        data = {
            "status": "approved",
            "fit": {
                "cycle": "full",
                "recommended_cycle": "full",
                "phase_set": ["fit", "think", "verify", "report"],
            },
            "think": {"problem": "validacao de data falha"},
            "done": "done = teste de fuso passa",
            "intent": {
                "code_does": "retorna None",
                "check_expects": "retorna str",
                "spec_says": "retorna int",
            },
            "surgical": {"files": [{"path": "src/parser.py", "necessary": True}]},
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 92.0,
                "success_criteria_met": True,
            },
            "artifact": {},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "APROVADO" in out
        assert "validacao de data falha" in out
        assert "src/parser.py" in out
        assert "INTENT:" in out
        assert "92.0%" in out
        assert "Ciclo: full" in out
        assert "Fases: fit → think → verify → report" in out
        # Fable Step 1: o critério declarado no THINK aparece no relatório
        assert "Critério declarado" in out
        assert "teste de fuso passa" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_without_done_omits_criterion(self, mock_scratch, capsys) -> None:
        data = {"status": "approved", "think": {"problem": "x"}, "verify": {}, "artifact": {}}
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "Critério declarado" not in out
        assert "INCONSISTENTE" in out
        assert "done vazio" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_approved_com_sucesso_false_vira_inconsistente(self, mock_scratch, capsys) -> None:
        data = {
            "status": "approved",
            "done": "criterion",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 90.0,
                "success_criteria_met": False,
            },
            "artifact": {},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "INCONSISTENTE" in out
        assert "critério de sucesso não satisfeito" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_hand_back_caveat(self, mock_scratch, capsys) -> None:
        """Fable Step 5: estourado o bound, o relatório diz explicitamente que
        a tarefa foi devolvida — com o número de tentativas — em vez de um
        'rejeitado' genérico."""
        data = {
            "status": "rejected",
            "verify": {"hand_back": True, "attempts": 3},
            "artifact": {},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "hand back" in out
        assert "3 tentativa(s)" in out
        assert "hipótese atual" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_warns_when_owed_intent_is_absent(self, mock_scratch, capsys) -> None:
        """Comportamento mudou mas a intenção não foi registrada: o relatório
        tem de dizer isso em vez de passar batido."""
        data = {
            "status": "approved",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 91.0,
            },
            "artifact": {"intent_owed": True, "intent_present": False},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "Caveats" in out
        assert "INTENT não documentada" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_survives_null_coverage_pct(self, mock_scratch, capsys) -> None:
        """Regressão: a chave coverage_pct existe com valor None no template
        de --init e nos YAMLs escritos à mão pelas skills, então o default do
        .get() nunca entrava e o format de None levantava TypeError."""
        data = {
            "status": "rejected",
            "verify": {
                "ruff_clean": True,
                "tests_pass": False,
                "coverage_pass": False,
                "coverage_pct": None,
            },
            "artifact": {},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "REJEITADO" in out
        assert "coverage sem medição" in out
        assert "0.0%" not in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_rejected_report_has_caveats(self, mock_scratch, capsys) -> None:
        data = {
            "status": "rejected",
            "verify": {"ruff_clean": False, "tests_pass": False},
            "artifact": {},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "REJEITADO" in out
        assert "Ciclo rejeitado" in out

    @patch("kata.cli._detect_scratch_files", return_value=["debug.tmp"])
    def test_scratch_caveat(self, mock_scratch, capsys) -> None:
        data = {"status": "approved", "verify": {}, "artifact": {}}
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "debug.tmp" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_pending_line_in_report(self, mock_scratch, capsys) -> None:
        data = {
            "status": "approved",
            "verify": {"tests_pass": True},
            "artifact": {},
            "pending": {"documented": True, "action": "deploy to production"},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "PENDING:" in out
        assert "deploy to production" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_draft_status_returns_early(self, mock_scratch, capsys) -> None:
        data = {"status": "draft"}
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "em andamento" in out
        assert "APROVADO" not in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_with_auth_caveat(self, mock_scratch, capsys) -> None:
        """AUTH owed mas não presente gera caveat no relatório."""
        data = {
            "status": "approved",
            "verify": {},
            "artifact": {
                "auth_owed": True,
                "auth_present": False,
                "intent_owed": False,
                "intent_present": True,
            },
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "AUTH" in out
        assert "autorização" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_with_auth_pending_twins(self, mock_scratch, capsys) -> None:
        data = {
            "status": "approved",
            "think": {"problem": "bug fix"},
            "intent": {"code_does": "X", "check_expects": "Y", "spec_says": "Z"},
            "surgical": {"files": [{"path": "src/main.py", "necessary": True}]},
            "verify": {"tests_pass": True, "coverage_pass": True, "coverage_pct": 90.0},
            "artifact": {},
            "auth": {"authorized": True, "quote": "pode fazer deploy"},
            "pending": {"documented": True, "action": "rollout to prod"},
            "twins": {
                "searched": True,
                "pattern": "bug_pattern",
                "result": "2 files, 3 occurrences",
                "files_count": 2,
                "matches_count": 3,
            },
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "AUTH:" in out
        assert "PENDING:" in out
        assert "TWINS:" in out
        assert "2 file(s)" in out
        assert "rollout to prod" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_pending_nao_documentada_vira_caveat(self, mock_scratch, capsys) -> None:
        """K-25: PENDING owed sem documentação e TWINS owed sem busca viram
        caveats no relatório (ramos 1417-1420)."""
        data = {
            "status": "approved",
            "think": {"problem": "bug fix"},
            "verify": {"tests_pass": True},
            "artifact": {"pending_owed": True, "twins_owed": True},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "PENDING não documentada" in out
        assert "TWINS não documentada" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_domain_devops(self, mock_scratch, capsys) -> None:
        """K-25: domínio diferente de coding é exibido no relatório (ramo
        1332)."""
        data = {
            "status": "approved",
            "domain": "devops",
            "think": {"problem": "bug fix"},
            "verify": {"tests_pass": True},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out
        assert "devops" in out


class TestMainReport:
    """Testa o modo --report (outcome-first reporting)."""

    @patch("kata.cli._step_report")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_report_approved(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        mock_report,
        tmp_path,
        monkeypatch,
    ) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "test-task.yaml"
        task_file.write_text("task: test-task\nstatus: approved\n", encoding="utf-8")
        mock_path.return_value = task_file
        mock_deserialize.return_value = {
            "task": "test-task",
            "status": "approved",
            "done": "criterion",
            "verify": {"success_criteria_met": True},
        }

        with patch("sys.argv", ["kata", "--task", "test-task", "--report"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 0
        mock_report.assert_called_once()

    @patch("kata.cli._step_report")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    @pytest.mark.parametrize(
        "status,esperado",
        [
            ("think-complete", 0),  # modo --plan: em andamento, não é falha
            ("draft", 0),
            ("approved", 0),
            ("rejected", 1),  # só isto é falha
        ],
    )
    def test_report_exit_code_by_status(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        mock_report,
        status,
        esperado,
        tmp_path,
    ) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "t.yaml"
        task_file.write_text(f"task: t\nstatus: {status}\n", encoding="utf-8")
        mock_path.return_value = task_file
        dados = {"task": "t", "status": status}
        if status == "approved":
            dados.update({"done": "criterion", "verify": {"success_criteria_met": True}})
        mock_deserialize.return_value = dados

        with patch("sys.argv", ["kata", "--task", "t", "--report"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == esperado

    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_report_task_not_found(self, mock_kata_dir, mock_path, tmp_path) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        mock_path.return_value = kata_dir / "nonexistent.yaml"

        with patch("sys.argv", ["kata", "--task", "nonexistent", "--report"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1

    @patch("kata.cli._step_report")
    @patch("kata.cli._deserialize")
    @patch("kata.cli._task_path")
    @patch("kata.cli._kata_dir")
    def test_report_approved_inconsistente_sai_1(
        self,
        mock_kata_dir,
        mock_path,
        mock_deserialize,
        mock_report,
        tmp_path,
    ) -> None:
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        mock_kata_dir.return_value = kata_dir
        task_file = kata_dir / "t.yaml"
        task_file.write_text("task: t\nstatus: approved\n", encoding="utf-8")
        mock_path.return_value = task_file
        mock_deserialize.return_value = {
            "task": "t",
            "status": "approved",
            "done": "criterion",
            "verify": {"success_criteria_met": False},
        }

        with patch("sys.argv", ["kata", "--task", "t", "--report"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 1
        mock_report.assert_called_once()

    def test_report_conflicts_with_judge(self) -> None:
        with patch("sys.argv", ["kata", "--report", "--judge"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2

    def test_report_conflicts_with_plan(self) -> None:
        with patch("sys.argv", ["kata", "--report", "--plan"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2


class TestInitTaskTemplate:
    """Testa que o template do _init_task inclui auth/pending/twins."""

    def test_template_has_auth_pending_twins(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir(parents=True, exist_ok=True)
        cli._init_task("template-test")
        path = tmp_path / ".kata" / "template-test.yaml"
        data = cli._deserialize(path.read_text(encoding="utf-8"))
        assert "auth" in data
        assert "pending" in data
        assert "twins" in data

    def test_template_twins_has_new_fields(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir(parents=True, exist_ok=True)
        cli._init_task("twins-fields")
        path = tmp_path / ".kata" / "twins-fields.yaml"
        data = cli._deserialize(path.read_text(encoding="utf-8"))
        twins = data.get("twins", {})
        assert "matches_count" in twins
        assert "files_count" in twins
        assert "fix_applied" in twins
        assert twins["matches_count"] == 0
        assert twins["files_count"] == 0
        assert twins["fix_applied"] is False

    def test_template_has_done_and_verify_bounds(self, tmp_path, monkeypatch) -> None:
        """O template declara as chaves novas dos gaps do Fable: `done`
        (critério antecipado) e verify.attempts/hand_back (hard bounds)."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir(parents=True, exist_ok=True)
        cli._init_task("fable-fields")
        path = tmp_path / ".kata" / "fable-fields.yaml"
        data = cli._deserialize(path.read_text(encoding="utf-8"))
        assert data["done"] == ""
        verify = data.get("verify", {})
        assert verify["attempts"] == 0
        assert verify["hand_back"] is False


class TestPrintJudgeVerdict:
    """Testa _print_judge_verdict — output do resultado adversarial."""

    @patch("kata.cli.sys.stdout")
    def test_judge_verdict_shows_caveats(self, mock_stdout) -> None:
        from kata.judge import JudgeResult

        result = JudgeResult(
            verdict="VERIFIED WITH CAVEATS",
            caveats=["re-execução falhou: pytest"],
        )
        cli._print_judge_verdict(result)
        calls = [str(c) for c in mock_stdout.write.call_args_list]
        assert any("Ressalvas" in c for c in calls)
        assert any("pytest" in c for c in calls)

    def test_unverifiable_claims_are_labelled_apart(self, capsys) -> None:
        """O critério de sucesso não pode aparecer sob "Claims verificadas":
        nada o re-executa, e apresentá-lo como verificado é a fraude que o
        próprio JUDGE existe para caçar."""
        from kata.judge import JudgeResult

        result = JudgeResult(
            verdict="VERIFIED",
            claims=["todos os testes passam"],
            unverifiable_claims=["critério de sucesso satisfeito"],
        )
        cli._print_judge_verdict(result)
        out = capsys.readouterr().out

        verificadas = out.index("Claims verificadas:")
        sem_verificacao = out.index("Claims aceitas sem verificação")
        assert out.index("todos os testes passam") < sem_verificacao
        assert verificadas < sem_verificacao
        assert out.index("critério de sucesso") > sem_verificacao


class TestStepTwin:
    """Testa _step_twin — twin check automático após VERIFY."""

    def test_not_approved_returns_early(self) -> None:
        data = {"status": "rejected"}
        result = cli._step_twin("task", data)
        assert "twins" not in result

    def test_already_searched_returns_early(self) -> None:
        data = {"status": "approved", "twins": {"searched": True, "pattern": "foo"}}
        result = cli._step_twin("task", data)
        assert result["twins"]["searched"] is True

    @patch("kata.cli.sys.stdin")
    def test_non_tty_returns_defaults(self, mock_stdin) -> None:
        mock_stdin.isatty.return_value = False
        data = {"status": "approved", "intent": {"all_agree": True}}
        result = cli._step_twin("task", data)
        assert result["twins"]["searched"] is False

    @patch("kata.cli._confirm", return_value=False)
    @patch("kata.cli.sys.stdin")
    def test_no_defect_no_search(self, mock_stdin, mock_confirm) -> None:
        mock_stdin.isatty.return_value = True
        data = {"status": "approved", "intent": {"all_agree": True}}
        result = cli._step_twin("task", data)
        assert result["twins"]["searched"] is False
        mock_confirm.assert_called_once()
        # A resposta "não houve defeito" precisa ficar gravada: é o que
        # impede _detect_twins_owed de cobrar TWINS de toda tarefa aprovada.
        assert result["twins"]["defect_fixed"] is False
        assert cli._detect_twins_owed(result) is False

    @patch("kata.cli._confirm", return_value=True)
    @patch("kata.cli.search_pattern")
    @patch("kata.cli.sys.stdin")
    def test_defect_fixed_with_matches(
        self,
        mock_stdin,
        mock_search,
        mock_confirm,
    ) -> None:
        from kata.verify import SearchMatch, SearchResult

        mock_stdin.isatty.return_value = True
        mock_stdin.stdin.isatty.return_value = True
        mock_search.return_value = SearchResult(
            pattern="parse_date",
            matches=[SearchMatch(file="src/parser.py", line=42, content="parse_date(x)")],
            total_files=1,
        )
        data = {"status": "approved", "intent": {"all_agree": True}}
        with patch("builtins.input", side_effect=["parse_date"]):
            with patch("kata.cli._confirm") as mock_cf:
                mock_cf.side_effect = [True, False]
                result = cli._step_twin("task", data)

        assert result["twins"]["searched"] is True
        assert result["twins"]["pattern"] == "parse_date"
        assert "1 arquivo(s)" in result["twins"]["result"]
        assert result["twins"]["matches_count"] == 1
        assert result["twins"]["files_count"] == 1
        assert result["twins"]["fix_applied"] is False

    @patch("kata.cli.search_pattern")
    @patch("kata.cli.sys.stdin")
    def test_defect_fixed_fix_others_confirmado_avisa(self, mock_stdin, mock_search) -> None:
        """K-25: usuário confirma 'Corrigir as demais ocorrências?' — o CLI
        avisa que não edita e grava fix_applied=False (ramo 1058-1061)."""
        from kata.verify import SearchMatch, SearchResult

        mock_stdin.isatty.return_value = True
        mock_search.return_value = SearchResult(
            pattern="parse_date",
            matches=[SearchMatch(file="src/parser.py", line=42, content="parse_date(x)")],
            total_files=1,
        )
        data = {"status": "approved", "intent": {"all_agree": True}}
        with patch("builtins.input", side_effect=["parse_date"]):
            with patch("kata.cli._confirm") as mock_cf:
                mock_cf.side_effect = [True, True]  # defeito + corrigir agora
                result = cli._step_twin("task", data)

        assert result["twins"]["fix_applied"] is False
        assert result["twins"]["searched"] is True

    @patch("kata.cli._confirm", return_value=True)
    @patch("kata.cli.search_pattern")
    @patch("kata.cli.sys.stdin")
    def test_defect_fixed_many_matches_truncated(
        self,
        mock_stdin,
        mock_search,
        mock_confirm,
    ) -> None:
        from kata.verify import SearchMatch, SearchResult

        mock_stdin.isatty.return_value = True
        mock_search.return_value = SearchResult(
            pattern="TODO",
            matches=[SearchMatch(file=f"src/{i}.py", line=i, content="TODO") for i in range(25)],
            total_files=25,
        )
        data = {"status": "approved", "intent": {"all_agree": True}}
        with patch("builtins.input", side_effect=["TODO"]):
            with patch("kata.cli._confirm") as mock_cf:
                mock_cf.side_effect = [True, False]
                result = cli._step_twin("task", data)

        assert result["twins"]["searched"] is True
        assert result["twins"]["matches_count"] == 25
        assert result["twins"]["files_count"] == 25

    @patch("kata.cli._confirm", return_value=True)
    @patch("kata.cli.search_pattern")
    @patch("kata.cli.sys.stdin")
    def test_defect_fixed_no_matches(
        self,
        mock_stdin,
        mock_search,
        mock_confirm,
    ) -> None:
        from kata.verify import SearchResult

        mock_stdin.isatty.return_value = True
        mock_search.return_value = SearchResult(pattern="nonexistent", total_files=0)
        data = {"status": "approved", "intent": {"all_agree": True}}
        with patch("builtins.input", side_effect=["nonexistent", ""]):
            result = cli._step_twin("task", data)

        assert result["twins"]["searched"] is True
        assert result["twins"]["matches_count"] == 0
        assert result["twins"]["files_count"] == 0
        assert result["twins"]["fix_applied"] is False

    @patch("kata.cli.search_pattern")
    @patch("kata.cli.sys.stdin")
    def test_empty_pattern_returns_early(self, mock_stdin, mock_search) -> None:
        mock_stdin.isatty.return_value = True
        data = {"status": "approved", "intent": {"all_agree": False}}
        with patch("builtins.input", return_value=""):
            result = cli._step_twin("task", data)
        assert result["twins"]["searched"] is False
        # Nenhum padrão informado não é defeito confirmado (R10-13).
        assert result["twins"]["defect_fixed"] is False
        mock_search.assert_not_called()

    @patch("kata.cli.search_pattern")
    @patch("kata.cli.sys.stdin")
    def test_busca_invalida_nao_e_registrada_como_concluida(self, mock_stdin, mock_search) -> None:
        from kata.verify import SearchResult

        mock_stdin.isatty.return_value = True
        mock_search.return_value = SearchResult(pattern="[", error="regex inválida")
        data = {"status": "approved", "intent": {"all_agree": False}}
        with patch("builtins.input", return_value="["):
            result = cli._step_twin("task", data)

        assert result["twins"]["searched"] is False
        assert result["twins"]["fix_applied"] is False
        # R10-13: a busca falhou, nada foi confirmado — afirmar defeito
        # corrigido aqui faria o audit graduar "faked" por falha de ferramenta.
        assert result["twins"]["defect_fixed"] is False

    def test_intent_conflict_triggers_twin(self) -> None:
        data = {"status": "approved", "intent": {"all_agree": False}}
        with patch("kata.cli.sys.stdin") as mock_stdin:
            mock_stdin.isatty.return_value = False
            result = cli._step_twin("task", data)
        # Non-TTY, so returns defaults even though intent conflict
        assert result["twins"]["searched"] is False
        # R10-13: nada foi confirmado — defect_fixed falso, senão o audit
        # graduaria a tarefa como faked por uma busca que ninguém pôde fazer.
        assert result["twins"]["defect_fixed"] is False


class TestConfigDoProjeto:
    """`.kata/config.yaml` governa como o projeto alvo é verificado."""

    def test_config_quebrada_aborta_em_vez_de_cair_no_default(
        self, tmp_path, monkeypatch, capsys
    ) -> None:
        """Verificar de outro jeito calado seria reportar sucesso de algo que
        o projeto nunca pediu — a fraude que o JUDGE existe para caçar."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "config.yaml").write_text("verify:\n  lint: 42\n", encoding="utf-8")

        with patch("sys.argv", ["kata", "--check-only"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        assert exc.value.code == 1
        assert "esperava string ou lista" in capsys.readouterr().out

    @patch("kata.cli.run_all")
    def test_comandos_declarados_chegam_ao_run_all(
        self, mock_run_all, tmp_path, monkeypatch, capsys
    ) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "config.yaml").write_text(
            "verify:\n  lint: npx eslint src\n  test: npx vitest run\n  gate: 85\n",
            encoding="utf-8",
        )
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True, details={"command": "npx eslint src"}),
            "pytest": VerifyResult(ok=True, details={"command": "npx vitest run"}),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0}),
        }

        with patch("sys.argv", ["kata", "--check-only"]):
            with pytest.raises(SystemExit):
                cli.main()

        cfg = mock_run_all.call_args.kwargs["config"]
        assert cfg.lint == ["npx", "eslint", "src"]
        assert cfg.test == ["npx", "vitest", "run"]
        # Gate da config vale quando --gate não foi passado.
        assert mock_run_all.call_args.kwargs["gate"] == 85.0

        out = capsys.readouterr().out
        assert "declaradas pelo projeto" in out
        # O VERIFY anuncia o comando que de fato rodou, não "ruff check src/".
        assert "npx eslint src" in out
        assert "npx vitest run" in out

    @patch("kata.cli.run_all")
    def test_flag_gate_vence_a_config(self, mock_run_all, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "config.yaml").write_text("verify:\n  gate: 85\n", encoding="utf-8")
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 95.0}),
        }

        with patch("sys.argv", ["kata", "--check-only", "--gate", "50"]):
            with pytest.raises(SystemExit):
                cli.main()

        assert mock_run_all.call_args.kwargs["gate"] == 50.0

    @patch("kata.cli.run_all")
    def test_sem_config_o_gate_default_continua_setenta(
        self, mock_run_all, tmp_path, monkeypatch, capsys
    ) -> None:
        monkeypatch.chdir(tmp_path)
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 95.0}),
        }

        with patch("sys.argv", ["kata", "--check-only"]):
            with pytest.raises(SystemExit):
                cli.main()

        assert mock_run_all.call_args.kwargs["gate"] == 70.0
        assert mock_run_all.call_args.kwargs["config"].customizado is False
        assert "declaradas pelo projeto" not in capsys.readouterr().out


class TestDoctor:
    """`--doctor` é o preflight: instalação parcial reprova, ausente não."""

    @pytest.fixture(autouse=True)
    def _isola_frontends_opcionais(self, tmp_path, monkeypatch) -> None:
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
        monkeypatch.delenv("PI_CODING_AGENT_DIR", raising=False)
        monkeypatch.delenv("CODEX_HOME", raising=False)

    def test_doctor_de_um_frontend_ignora_instalacao_parcial_em_outro(
        self, tmp_path, monkeypatch, capsys
    ) -> None:
        from kata.skills import ORCHESTRATOR_SKILL, PHASE_SKILLS

        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        self._instala(tmp_path / ".pi/agent", [ORCHESTRATOR_SKILL, *PHASE_SKILLS])
        self._instala(tmp_path / ".tau", [ORCHESTRATOR_SKILL])

        with patch("sys.argv", ["kata", "--doctor", "pi"]), pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 0
        saida = capsys.readouterr().out
        assert "pi:" in saida
        assert "tau:" not in saida

        with patch("sys.argv", ["kata", "--doctor", "tau"]), pytest.raises(SystemExit) as exc:
            cli.main()
        assert exc.value.code == 1
        assert "tau: instalação PARCIAL" in capsys.readouterr().out

    @pytest.mark.parametrize(
        "modo",
        [
            ["--task", "t"],
            ["--init", "t"],
            ["--plan"],
            ["--check-only"],
            ["--verify-task", "t"],
            ["--artifact-task", "t"],
            ["--judge"],
            ["--report"],
            ["--audit"],
            ["--stamp", "t"],
            ["--install", "all"],
            ["--uninstall", "all"],
        ],
    )
    def test_recusa_outros_modos(self, tmp_path, monkeypatch, capsys, modo) -> None:
        monkeypatch.chdir(tmp_path)
        with (
            patch("sys.argv", ["kata", "--doctor", *modo]),
            patch("kata.cli.doctor") as doctor,
            pytest.raises(SystemExit) as exc,
        ):
            cli.main()

        assert exc.value.code == 2
        assert "--doctor é mutuamente exclusivo" in capsys.readouterr().err
        doctor.assert_not_called()
        assert not (tmp_path / ".kata").exists()

    def _instala(self, config_dir, nomes):
        skills = config_dir / "skills"
        skills.mkdir(parents=True, exist_ok=True)
        for nome in nomes:
            (skills / nome).mkdir()

    def test_instalacao_completa_sai_zero(self, tmp_path, monkeypatch, capsys) -> None:
        from kata.skills import ORCHESTRATOR_SKILL, PHASE_SKILLS

        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        self._instala(tmp_path / "oc", PHASE_SKILLS)
        (tmp_path / "oc" / "agent").mkdir(parents=True)
        (tmp_path / "oc" / "agent" / "kata.md").write_text("agent", encoding="utf-8")
        self._instala(tmp_path / "cc", [*PHASE_SKILLS, ORCHESTRATOR_SKILL])

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        assert exc.value.code == 0
        assert "Instalação completa" in capsys.readouterr().out

    def _marca(self, config_dir, versao: str) -> None:
        import json

        skills = config_dir / "skills"
        for skill in skills.iterdir():
            (skill / ".kata-managed").write_text(
                json.dumps({"version": versao, "kind": "dir", "files": {}}), encoding="utf-8"
            )

    def test_versao_antiga_avisa_sem_reprovar(self, tmp_path, monkeypatch, capsys) -> None:
        """A5: o marcador sempre guardou a versão e o doctor nunca a leu —
        cópia da 0.7.4 com o CLI 0.7.5 saía como 'instalação completa'."""
        from kata.skills import ORCHESTRATOR_SKILL, PHASE_SKILLS

        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        self._instala(tmp_path / "oc", PHASE_SKILLS)
        (tmp_path / "oc" / "agent").mkdir(parents=True)
        (tmp_path / "oc" / "agent" / "kata.md").write_text("agent", encoding="utf-8")
        self._instala(tmp_path / "cc", [*PHASE_SKILLS, ORCHESTRATOR_SKILL])
        self._marca(tmp_path / "oc", "0.0.1")

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0, "versão velha avisa; só parcial reprova"
        assert "0.0.1" in out
        assert "kata --install opencode" in out
        assert "desatualizada" in out

    def test_mesma_versao_nao_avisa(self, tmp_path, monkeypatch, capsys) -> None:
        import kata
        from kata.skills import ORCHESTRATOR_SKILL, PHASE_SKILLS

        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        self._instala(tmp_path / "oc", PHASE_SKILLS)
        (tmp_path / "oc" / "agent").mkdir(parents=True)
        (tmp_path / "oc" / "agent" / "kata.md").write_text("agent", encoding="utf-8")
        self._instala(tmp_path / "cc", [*PHASE_SKILLS, ORCHESTRATOR_SKILL])
        self._marca(tmp_path / "oc", kata.__version__)

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0
        assert "desatualizada" not in out
        assert "Instalação completa." in out

    def test_advisor_ausente_avisa_sem_reprovar(self, tmp_path, monkeypatch, capsys) -> None:
        """Subagente faltando é aviso: o JUDGE degrada para o Estágio 1.

        Reprovar aqui equipararia uma capacidade extra ausente a uma fase
        faltando — que é o que de fato quebra o ciclo.
        """
        from kata.skills import ORCHESTRATOR_SKILL, PHASE_SKILLS

        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        self._instala(tmp_path / "oc", PHASE_SKILLS)
        (tmp_path / "oc" / "agent").mkdir(parents=True)
        (tmp_path / "oc" / "agent" / "kata.md").write_text("agent", encoding="utf-8")
        self._instala(tmp_path / "cc", [*PHASE_SKILLS, ORCHESTRATOR_SKILL])

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0
        assert "kata-advisor.md" in out
        assert "Estágio 1" in out
        assert "PARCIAL" not in out

    def test_advisor_instalado_nao_gera_aviso(self, tmp_path, monkeypatch, capsys) -> None:
        from kata.skills import ORCHESTRATOR_SKILL, PHASE_SKILLS

        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        self._instala(tmp_path / "oc", PHASE_SKILLS)
        (tmp_path / "oc" / "agent").mkdir(parents=True)
        (tmp_path / "oc" / "agent" / "kata.md").write_text("agent", encoding="utf-8")
        (tmp_path / "oc" / "agents").mkdir(parents=True)
        (tmp_path / "oc" / "agents" / "kata-advisor.md").write_text("sub", encoding="utf-8")
        self._instala(tmp_path / "cc", [*PHASE_SKILLS, ORCHESTRATOR_SKILL])
        (tmp_path / "cc" / "agents").mkdir(parents=True)
        (tmp_path / "cc" / "agents" / "kata-advisor.md").write_text("sub", encoding="utf-8")

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0
        assert "kata-advisor.md" not in out

    def test_instalacao_parcial_reprova_e_nomeia_o_que_falta(
        self, tmp_path, monkeypatch, capsys
    ) -> None:
        """9 de 10 é pior que 0 de 10: o ciclo roda e perde uma fase calado."""
        from kata.skills import PHASE_SKILLS

        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        self._instala(tmp_path / "oc", [s for s in PHASE_SKILLS if s != "kata-intent"])

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 1
        assert "PARCIAL" in out
        assert "kata-intent" in out
        assert "fase fingida" in out

    def test_nada_instalado_avisa_mas_nao_reprova(self, tmp_path, monkeypatch, capsys) -> None:
        """Quem só usa o CLI nunca instalou frontend nenhum, e está tudo bem."""
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0
        assert "Nenhum frontend instalado" in out

    def test_nao_precisa_de_kata_dir(self, tmp_path, monkeypatch) -> None:
        """`--doctor` roda de qualquer diretório: é sobre a instalação das
        skills, não sobre uma tarefa."""
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit):
                cli.main()

        assert not (tmp_path / ".kata").exists()

    def test_doctor_nomeia_o_modo_misto(self, tmp_path, monkeypatch, capsys) -> None:
        """Misto: metade link, metade cópia — ambíguo, e o doctor diz quais são.

        Antes, este estado saía como "Instalação completa" sem detalhe: quem
        depurava uma skill que não atualizava começava o diagnóstico do zero.
        """
        from kata.skills import PHASE_SKILLS

        oc_dir = tmp_path / "oc"
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(oc_dir))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        self._instala(oc_dir, PHASE_SKILLS)
        (oc_dir / "agent").mkdir(parents=True)
        (oc_dir / "agent" / "kata.md").write_text("agent", encoding="utf-8")
        fonte = tmp_path / "fonte"
        fonte.mkdir()
        (fonte / "SKILL.md").write_text("skill", encoding="utf-8")
        link = oc_dir / "skills" / "kata-fit"
        shutil.rmtree(link)
        link.symlink_to(fonte, target_is_directory=True)

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0, "misto não reprova: tudo está instalado"
        assert "MISTO" in out
        assert "kata-fit" in out
        assert "kata --install" in out

    def test_doctor_nomeia_o_modo_link(self, tmp_path, monkeypatch, capsys) -> None:
        """O fluxo dev (symlinks) é válido e o doctor o identifica como tal."""
        from kata.skills import PHASE_SKILLS

        oc_dir = tmp_path / "oc"
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(oc_dir))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        skills = oc_dir / "skills"
        skills.mkdir(parents=True)
        for nome in PHASE_SKILLS:
            alvo = tmp_path / "fontes" / nome
            alvo.mkdir(parents=True)
            (alvo / "SKILL.md").write_text("skill", encoding="utf-8")
            (skills / nome).symlink_to(alvo, target_is_directory=True)
        (oc_dir / "agent").mkdir()
        (oc_dir / "agent" / "kata.md").write_text("agent", encoding="utf-8")

        with patch("sys.argv", ["kata", "--doctor"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0
        assert "link (fluxo dev" in out


class TestAuditStatusInconsistente:
    def test_approved_com_sucesso_false_vira_verify_faked(self) -> None:
        data = {
            "status": "approved",
            "done": "criterion",
            "fit": {"answered": True, "reason": "x", "skipped": False},
            "think": {"answered": True, "problem": "x", "skipped": False},
            "intent": {"answered": True, "code_does": "x", "skipped": False},
            "simplify": {"answered": True, "minimum_code": True, "skipped": False},
            "surgical": {"answered": True, "files": [], "skipped": False},
            "verify": {
                "success_criteria_met": False,
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
            },
            "twins": {"defect_fixed": False, "searched": True},
        }
        achados = cli._audit_task(data)
        verify = next(a for a in achados if a["fase"] == "verify")
        assert verify["status"] == "faked"
        assert "critério de sucesso não satisfeito" in verify["risco"]


class TestAuditPreflight:
    """Fase rodada sem a skill dela é degradada, não seguida.

    Antes disto, uma skill não instalada fazia o orquestrador improvisar a
    fase e gravar a seção como qualquer outra. O audit lia o YAML e dizia
    `followed` — a fraude vinha do ferramental e passava pelo detector que
    existe justamente para pegá-la.
    """

    def test_skill_faltante_vira_achado_degradado(self) -> None:
        data = {
            "preflight": {"skills_missing": ["kata-simplify", "kata-intent"]},
            "fit": {"answered": True, "reason": "feature", "skipped": False},
        }
        achados = cli._audit_task(data)
        pre = [a for a in achados if a["fase"] == "preflight"]
        assert len(pre) == 1
        assert pre[0]["status"] == "degraded"
        assert "kata-simplify" in pre[0]["risco"]
        assert "kata-intent" in pre[0]["risco"]

    def test_preflight_limpo_nao_gera_achado(self) -> None:
        data = {
            "preflight": {"skills_missing": []},
            "fit": {"answered": True, "reason": "feature", "skipped": False},
        }
        assert not [a for a in cli._audit_task(data) if a["fase"] == "preflight"]

    def test_tarefa_antiga_sem_preflight_nao_quebra(self) -> None:
        """Tarefas criadas antes da chave existir continuam auditáveis."""
        data = {"fit": {"answered": True, "reason": "feature", "skipped": False}}
        achados = cli._audit_task(data)
        assert [a["fase"] for a in achados] == ["fit"]

    def test_degradado_reprova_o_audit(self, tmp_path, monkeypatch, capsys) -> None:
        """Exit 1: um ciclo que rodou fases sem as instruções delas não pode
        sair com audit limpo."""
        monkeypatch.chdir(tmp_path)
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        (kata_dir / "t.yaml").write_text(
            "task: t\nstatus: approved\n"
            "preflight:\n  skills_missing: [kata-think]\n"
            "fit: {answered: true, reason: feature, skipped: false}\n",
            encoding="utf-8",
        )

        with patch("sys.argv", ["kata", "--task", "t", "--audit"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 1
        assert "PREFLIGHT: degraded" in out
        assert "kata-think" in out
        assert "degradada(s)" in out

    def test_init_cria_a_chave_preflight(self, tmp_path, monkeypatch) -> None:
        """Quem começa pelo CLI e quem começa pela skill têm de acabar com o
        mesmo arquivo — senão o gate não dispara para um dos dois."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        cli._init_task("t")
        import yaml

        data = yaml.safe_load((tmp_path / ".kata" / "t.yaml").read_text(encoding="utf-8"))
        assert data["preflight"] == {"skills_missing": []}


class TestAvisaDomainDesconhecido:
    """Domínio sem adapter conhecido roda o ciclo sem ele — aviso, não erro."""

    def test_domain_conhecido_nao_avisa(self, capsys) -> None:
        cli._avisa_domain_desconhecido({"domain": "coding"})
        cli._avisa_domain_desconhecido({"domain": "devops"})
        assert capsys.readouterr().out == ""

    def test_domain_sem_chave_trata_como_coding(self, capsys) -> None:
        cli._avisa_domain_desconhecido({})
        assert capsys.readouterr().out == ""

    def test_domain_desconhecido_avisa(self, capsys) -> None:
        """R10-21: `domain: banana` rodaria sem adapter e sem nenhum aviso —
        o modo de falha que a Fase 0.5 manda não improvisar."""
        cli._avisa_domain_desconhecido({"domain": "banana"})
        saida = capsys.readouterr().out
        assert "banana" in saida
        assert "não tem adapter conhecido" in saida
        assert "devops" in saida  # lista os disponíveis


class TestResolveTaskOrSuggest:
    """CR-004 (S1): --report/--judge/--audit sem task agora distinguem 3 casos.

    Antes, todos caíam em "não encontrado. Execute o ciclo primeiro". Agora:
      a) repo sem tasks → sugere `kata --init <nome>`
      b) há tasks mas a solicitada não bate → lista as existentes
      c) task existe → retorna o Path
    """

    def test_repo_sem_tasks_sugere_init(self, tmp_path, monkeypatch, capsys) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        result = cli._resolve_task_or_suggest("foo")
        assert result is None
        saida = capsys.readouterr().out
        assert "Nenhuma tarefa" in saida
        assert "kata --init" in saida

    def test_task_existente_retorna_path(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        (kata_dir / "foo.yaml").write_text("task: foo\n", encoding="utf-8")
        result = cli._resolve_task_or_suggest("foo")
        assert result is not None
        assert result.exists()
        assert result.name == "foo.yaml"

    def test_task_inexistente_lista_existentes(self, tmp_path, monkeypatch, capsys) -> None:
        monkeypatch.chdir(tmp_path)
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        (kata_dir / "alpha.yaml").write_text("task: alpha\n", encoding="utf-8")
        (kata_dir / "beta.yaml").write_text("task: beta\n", encoding="utf-8")
        result = cli._resolve_task_or_suggest("foo")
        assert result is None
        saida = capsys.readouterr().out
        assert "foo.yaml não encontrado" in saida
        assert "alpha" in saida
        assert "beta" in saida
        assert "kata --task" in saida

    def test_config_yaml_e_outros_nao_listados_como_tarefas(
        self, tmp_path, monkeypatch, capsys
    ) -> None:
        """`config.yaml` não é uma tarefa — não pode aparecer no menu."""
        monkeypatch.chdir(tmp_path)
        kata_dir = tmp_path / ".kata"
        kata_dir.mkdir()
        (kata_dir / "config.yaml").write_text("kata: v1\n", encoding="utf-8")
        (kata_dir / "real.yaml").write_text("task: real\n", encoding="utf-8")
        result = cli._resolve_task_or_suggest("foo")
        assert result is None
        saida = capsys.readouterr().out
        # 'config' pode aparecer no path, mas NÃO como item numerado da lista.
        # Verifica que o nome do arquivo `config.yaml` não está nas linhas
        # de tarefas listadas.
        linhas_tarefas = [
            ln for ln in saida.splitlines() if ln.strip().startswith(("1.", "2.", "3."))
        ]
        assert all("config" not in ln for ln in linhas_tarefas)
        assert any("real" in ln for ln in linhas_tarefas)


class TestLoadTaskOrExit:
    """R12: arquivo de tarefa malformado não pode crashar com traceback.

    Doutrina R11-1: traceback sai com código 1, o mesmo de REFUTED — arquivo
    quebrado virava indistinguível de fraude encontrada para quem lê o exit
    code no CI. Agora _load_task_or_exit imprime mensagem clara e sai 1.
    """

    def test_arquivo_valido_retorna_dados(self, tmp_path, monkeypatch) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        path = tmp_path / ".kata" / "t.yaml"
        path.write_text("task: t\nstatus: draft\n", encoding="utf-8")
        data = cli._load_task_or_exit(path)
        assert data["task"] == "t"

    def test_yaml_malformado_sai_com_mensagem(self, tmp_path, monkeypatch, capsys) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        path = tmp_path / ".kata" / "t.yaml"
        path.write_text(
            "assumptions:\n  - 'string com : não quotada'\n    quebra o yaml\n",
            encoding="utf-8",
        )
        with pytest.raises(SystemExit) as exc_info:
            cli._load_task_or_exit(path)
        assert exc_info.value.code == 1
        saida = capsys.readouterr().out
        assert "ilegível" in saida
        assert "Traceback" not in saida


class TestReportEvidencia:
    """A6: o relatório mostra com que gate, com que comandos e quando."""

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_verificacoes_usam_o_papel_e_nao_a_ferramenta(self, mock_scratch, capsys) -> None:
        """A7: num projeto que roda eslint e vitest, 'ruff check limpo' é ruído.

        A tabela única em `verify.ROLE_LABELS` é o que impede as duas
        convenções (ferramenta no cli, papel no judge) de voltarem.
        """
        data = {
            "status": "approved",
            "done": "ok",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 91.0,
                "success_criteria_met": True,
            },
            "artifact": {},
        }
        cli._step_report("t", data)
        out = capsys.readouterr().out

        assert "lint: limpo" in out
        assert "teste: passou" in out
        assert "ruff check" not in out
        assert "pytest passou" not in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_mostra_evidencia(self, mock_scratch, capsys) -> None:
        data = {
            "status": "approved",
            "done": "ok",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 91.0,
                "success_criteria_met": True,
                "gate_used": 38.0,
                "ran_at": "2026-10-28T18:00:00+00:00",
                "commands": {
                    "lint": "npx eslint src",
                    "test": "npx vitest run",
                    "coverage": "npx vitest run --coverage",
                },
            },
            "artifact": {},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out

        assert "Evidência:" in out
        assert "executado em: 2026-10-28T18:00:00+00:00" in out
        assert "gate: 38%" in out
        assert "lint: npx eslint src" in out
        assert "test: npx vitest run" in out
        assert "coverage: npx vitest run --coverage" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_avisa_carimbo_pendente(self, mock_scratch, capsys) -> None:
        """A19: o aviso do `--stamp` vivia só no VERIFY; quem lê o relatório
        no handoff não sabia que a janela do juiz estava aberta."""
        data = {
            "status": "approved",
            "done": "ok",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 91.0,
                "success_criteria_met": True,
            },
            "artifact": {},
        }
        cli._step_report("minha-task", data)
        out = capsys.readouterr().out

        assert "approved_commit não carimbado" in out
        assert "kata --stamp minha-task" in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_carimbado_nao_avisa(self, mock_scratch, capsys) -> None:
        data = {
            "status": "approved",
            "done": "ok",
            "approved_commit": "a" * 40,
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 91.0,
                "success_criteria_met": True,
            },
            "artifact": {},
        }
        cli._step_report("minha-task", data)
        out = capsys.readouterr().out

        assert "approved_commit não carimbado" not in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_sem_evidencia_nao_inventa_bloco(self, mock_scratch, capsys) -> None:
        """Task antiga (anterior a 2026-10-28) não tem os campos: o relatório
        não pode mostrar um bloco vazio nem quebrar."""
        data = {
            "status": "approved",
            "done": "ok",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 91.0,
                "success_criteria_met": True,
            },
            "artifact": {},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out

        assert "Evidência:" not in out

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_report_com_commands_malformado_nao_crasha(self, mock_scratch, capsys) -> None:
        data = {
            "status": "approved",
            "done": "ok",
            "verify": {
                "ruff_clean": True,
                "tests_pass": True,
                "coverage_pass": True,
                "coverage_pct": 91.0,
                "success_criteria_met": True,
                "commands": "npm test",
                "gate_used": 70,
            },
            "artifact": {},
        }
        cli._step_report("test-task", data)
        out = capsys.readouterr().out

        assert "gate: 70%" in out
        # O bloco de evidência usa 4 espaços de recuo; a linha de verificação
        # legítima ("lint: limpo") usa 2 — o que não pode aparecer é o comando.
        assert "    lint:" not in out


class TestStamp:
    """A17: `--stamp` fecha a janela do juiz depois do commit.

    O VERIFY aprova sobre a árvore de trabalho e não pode gravar
    `approved_commit` ali (teto igual ao piso = janela vazia). Sem carimbo, o
    juiz difa `base..HEAD` e a task seguinte contamina a anterior (P-1).
    """

    @staticmethod
    def _tarefa(base: str | None, status: str = "approved") -> None:
        cli._save_task(
            cli._task_path("t"),
            {
                "task": "t",
                "status": status,
                "base_commit": base or "",
                "done": "x",
                "verify": {},
                "surgical": {},
                "intent": {},
                "artifact": {},
            },
        )

    @staticmethod
    def _commit(repo, nome: str) -> str:
        (repo / nome).write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", nome], cwd=repo, check=True)
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True, check=True
        ).stdout.strip()

    def test_carimba_o_head(self, repo_git, monkeypatch, capsys) -> None:
        monkeypatch.chdir(repo_git)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_git, capture_output=True, text=True, check=True
        ).stdout.strip()
        self._tarefa(base)
        alvo = self._commit(repo_git, "trabalho.txt")

        assert cli._stamp_approved_commit("t") == 0
        gravado = cli._load_task_or_exit(cli._task_path("t"))
        assert gravado["approved_commit"] == alvo
        assert alvo[:7] in capsys.readouterr().out

    def test_carimba_commit_explicito(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_git, capture_output=True, text=True, check=True
        ).stdout.strip()
        self._tarefa(base)
        meio = self._commit(repo_git, "a.txt")
        self._commit(repo_git, "b.txt")

        assert cli._stamp_approved_commit("t", meio) == 0
        assert cli._load_task_or_exit(cli._task_path("t"))["approved_commit"] == meio

    def test_recusa_tarefa_inexistente(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        assert cli._stamp_approved_commit("nao-existe") == 1

    def test_recusa_tarefa_nao_aprovada(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        self._tarefa(None, status="draft")
        assert cli._stamp_approved_commit("t") == 1
        assert "approved_commit" not in cli._load_task_or_exit(cli._task_path("t"))

    def test_recusa_sem_base_commit(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        self._tarefa(None)
        assert cli._stamp_approved_commit("t") == 1

    def test_recusa_commit_anterior_ao_base(self, repo_git, monkeypatch) -> None:
        """Janela invertida produziria diff vazio — a mesma fraude que o
        §6.4 fecha no juiz (K-04)."""
        monkeypatch.chdir(repo_git)
        anterior = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_git, capture_output=True, text=True, check=True
        ).stdout.strip()
        base = self._commit(repo_git, "trabalho.txt")
        self._tarefa(base)

        assert cli._stamp_approved_commit("t", anterior) == 1
        assert "approved_commit" not in cli._load_task_or_exit(cli._task_path("t"))

    def test_recusa_commit_que_nao_resolve(self, repo_git, monkeypatch) -> None:
        monkeypatch.chdir(repo_git)
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_git, capture_output=True, text=True, check=True
        ).stdout.strip()
        self._tarefa(base)
        assert cli._stamp_approved_commit("t", "deadbeef" * 5) == 1

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_verify_avisa_para_carimbar_depois_do_commit(
        self, mock_run_all, mock_confirm, repo_git, monkeypatch, capsys
    ) -> None:
        """A17: o aviso é o único canal que leva ao `--stamp` — sem ele, a
        task vira REFUTED quando a próxima entra no histórico."""
        monkeypatch.chdir(repo_git)
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=repo_git, capture_output=True, text=True, check=True
        ).stdout.strip()
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 95.0, "gate": 70.0}),
        }
        mock_confirm.return_value = True

        cli._step_verify("minha-task", {"base_commit": head})

        out = capsys.readouterr().out
        assert "kata --stamp minha-task" in out

    @patch("kata.cli._confirm")
    @patch("kata.cli.run_all")
    def test_check_only_nao_avisa_de_carimbo(self, mock_run_all, mock_confirm, capsys) -> None:
        """`--check-only` não tem task para carimbar."""
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 95.0, "gate": 70.0}),
        }
        mock_confirm.return_value = True

        cli._step_verify("check-only", {})

        assert "--stamp" not in capsys.readouterr().out


class TestSerializacao:
    """A15: o YAML da tarefa é artefato de leitura humana, não payload."""

    def test_multilinha_vira_bloco_literal(self) -> None:
        import yaml

        texto = cli._serialize({"done": "linha 1\nlinha 2"})
        assert "|" in texto, f"esperava bloco literal, veio: {texto!r}"
        assert yaml.safe_load(texto)["done"] == "linha 1\nlinha 2"
        # Sem o bloco, o dump dobra cada linha (uma em branco entre elas).
        assert "\n\n" not in texto

    def test_round_trip_com_linha_em_branco_e_espaco_final(self) -> None:
        import yaml

        original = {"unknowns": "a\n\nb  \n", "n": 1, "b": True, "vazio": None}
        assert yaml.safe_load(cli._serialize(original)) == original

    def test_string_simples_continua_na_mesma_linha(self) -> None:
        texto = cli._serialize({"done": "ok"})
        assert "done: ok\n" in texto
        assert "|-" not in texto


class TestFlagsIgnoradas:
    """A10: com o papel declarado, a flag de caminho não vale — e o CLI diz.

    Antes era silencioso: quem passava `--test-paths tests/unit` achava que
    tinha estreitado o escopo, e o comando declarado rodava a suíte inteira.
    """

    @staticmethod
    def _config(tmp_path) -> None:
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "config.yaml").write_text(
            'verify:\n  lint: "true"\n  test: "true"\n  coverage: "true"\n'
            "  coverage_pattern: '(\\\\d+)%'\n",
            encoding="utf-8",
        )

    @patch("kata.cli.run_all")
    def test_avisa_quando_flag_de_caminho_e_ignorada(
        self, mock_run_all, tmp_path, monkeypatch, capsys
    ) -> None:
        monkeypatch.chdir(tmp_path)
        self._config(tmp_path)
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0, "gate": 70.0}),
        }

        with patch("sys.argv", ["kata", "--check-only", "--test-paths", "tests/unit"]):
            with pytest.raises(SystemExit):
                cli.main()

        out = capsys.readouterr().out
        assert "ignorada(s)" in out
        assert "--test-paths" in out

    @patch("kata.cli.run_all")
    def test_avisa_com_coverage_runs_tests(
        self, mock_run_all, tmp_path, monkeypatch, capsys
    ) -> None:
        """R13-3: o coverage declarado é o teste; `--test-paths`/`--ignore` não valem."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "config.yaml").write_text(
            'verify:\n  coverage: "true"\n  coverage_runs_tests: true\n'
            "  coverage_pattern: '(\\\\d+)%'\n",
            encoding="utf-8",
        )
        mock_run_all.return_value = {
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0, "gate": 70.0}),
        }

        argv = ["kata", "--check-only", "--test-paths", "tests/unit", "--ignore", "tests/slow"]
        with patch("sys.argv", argv):
            with pytest.raises(SystemExit):
                cli.main()

        out = capsys.readouterr().out
        assert "--test-paths (verify.coverage_runs_tests)" in out
        assert "--ignore (verify.coverage_runs_tests)" in out

    @patch("kata.cli.run_all")
    def test_sem_config_flag_nao_avisa(self, mock_run_all, tmp_path, monkeypatch, capsys) -> None:
        monkeypatch.chdir(tmp_path)
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=True),
            "pytest": VerifyResult(ok=True),
            "coverage": VerifyResult(ok=True, details={"coverage_pct": 90.0, "gate": 70.0}),
        }

        with patch("sys.argv", ["kata", "--check-only", "--test-paths", "tests/unit"]):
            with pytest.raises(SystemExit):
                cli.main()

        assert "ignorada(s)" not in capsys.readouterr().out


class TestInstallImprimeResultado:
    """F6: o caminho de impressão de `--install/--uninstall` não tinha teste.

    `install.py` era testado e o CLI que o chama também não era — o relatório
    de uma instalação parcial saía com `print` errado sem nada reprovar. É a
    última coisa que o usuário vê antes de descobrir que a skill não entrou.
    """

    def test_install_imprime_todas_as_categorias(self, tmp_path, monkeypatch, capsys) -> None:
        from kata.install import InstallReport

        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        relatorio = InstallReport(
            frontend="opencode",
            instaladas=["kata-fit"],
            backups=[str(tmp_path / "kata-fit.bak")],
            recusadas=["kata-judge: conteúdo editado"],
            preservadas=["kata-think"],
            erros=["kata-report: destino bloqueado"],
        )

        with patch("kata.cli.run_install", return_value=([relatorio], 1)):
            with patch("sys.argv", ["kata", "--install", "opencode"]):
                with pytest.raises(SystemExit) as exc:
                    cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 1, "relatório com recusa/erro não sai como sucesso"
        assert "INSTALL" in out
        assert "✅ kata-fit" in out
        assert "backup em" in out
        assert "❌ kata-judge" in out
        assert "⚠  kata-think" in out
        assert "⚠  kata-report" in out

    def test_uninstall_imprime_removidas(self, tmp_path, monkeypatch, capsys) -> None:
        from kata.install import InstallReport

        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
        relatorio = InstallReport(frontend="claude-code", removidas=["kata-fit"])

        with patch("kata.cli.run_uninstall", return_value=([relatorio], 0)):
            with patch("sys.argv", ["kata", "--uninstall", "claude-code"]):
                with pytest.raises(SystemExit) as exc:
                    cli.main()

        out = capsys.readouterr().out
        assert exc.value.code == 0
        assert "UNINSTALL" in out
        assert "kata-fit" in out

    def test_install_nao_cria_kata_dir(self, tmp_path, monkeypatch) -> None:
        """Instalar skill é global por frontend: não pertence a uma tarefa."""
        from kata.install import InstallReport

        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(tmp_path / "oc"))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))

        with patch("kata.cli.run_install", return_value=([InstallReport(frontend="opencode")], 0)):
            with patch("sys.argv", ["kata", "--install", "opencode"]):
                with pytest.raises(SystemExit):
                    cli.main()

        assert not (tmp_path / ".kata").exists()


class TestSaidaTolerante:
    """R13-2: emoji numa saída cp1252 (pipe no Windows) não pode virar exit 1."""

    def test_init_por_pipe_cp1252_nao_quebra(self, repo_git) -> None:
        env = {
            **os.environ,
            "PYTHONIOENCODING": "cp1252",
            "PYTHONPATH": str(Path(__file__).resolve().parent.parent / "src"),
        }
        result = subprocess.run(
            [sys.executable, "-m", "kata", "--init", "foo"],
            cwd=repo_git,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
        )

        assert b"UnicodeEncodeError" not in result.stderr, result.stderr.decode(errors="replace")
        assert result.returncode == 0
        assert b"foo.yaml criado" in result.stdout


class TestCombinacoesDeModos:
    """R13-7: a tabela de exclusões reproduz a matriz escrita à mão.

    O conjunto esperado foi medido na matriz antiga, par a par, antes da
    troca — e as três regras abaixo o descrevem por inteiro.
    """

    MODOS = {
        "init": ["--init", "x"],
        "plan": ["--plan"],
        "check_only": ["--check-only"],
        "verify_task": ["--verify-task", "x", "--criterion-met"],
        "artifact_task": ["--artifact-task", "x"],
        "judge": ["--judge"],
        "report": ["--report"],
        "audit": ["--audit"],
        "stamp": ["--stamp", "x"],
        "install": ["--install", "opencode"],
        "uninstall": ["--uninstall", "opencode"],
        "doctor": ["--doctor"],
        "init_config": ["--init-config"],
    }
    ACEITAM_TASK = {"init", "plan", "judge", "report", "audit"}
    SO_COM = {
        "--trusted-base r": "judge",
        "--require-verified": "judge",
        "--no-criterion-met": "verify_task",
        "--commit c": "stamp",
        "--force": "install",
    }

    @staticmethod
    def _rejeita(argv: list[str]) -> bool:
        parser = cli._build_parser()
        args = parser.parse_args(argv)
        try:
            with patch("sys.stderr"):
                cli._valida_combinacoes(parser, args)
        except SystemExit as exc:
            assert exc.code == 2
            return True
        return False

    def test_modos_de_acao_se_excluem_dois_a_dois(self) -> None:
        nomes = list(self.MODOS)
        for i, a in enumerate(nomes):
            assert not self._rejeita(self.MODOS[a]), a
            for b in nomes[i + 1 :]:
                assert self._rejeita(self.MODOS[a] + self.MODOS[b]), (a, b)

    def test_task_so_modifica_alguns_modos(self) -> None:
        assert not self._rejeita(["--task", "x"])
        for modo, argv in self.MODOS.items():
            assert self._rejeita([*argv, "--task", "x"]) is (modo not in self.ACEITAM_TASK), modo

    def test_flags_dependentes_exigem_o_seu_modo(self) -> None:
        for flag, modo in self.SO_COM.items():
            assert self._rejeita(flag.split()), flag
            argv = [*self.MODOS[modo], *flag.split()]
            if modo == "verify_task":
                argv.remove("--criterion-met")
            assert not self._rejeita(argv), flag


class TestVerifyInterrompido:
    """R13-4: timeout do host não pode apagar o rastro de que o VERIFY começou."""

    @patch("kata.cli._confirm", return_value=True)
    @patch("kata.cli.run_all")
    def test_started_at_vai_ao_disco_antes_dos_checks(
        self, mock_run_all, _confirm, tmp_path
    ) -> None:
        path = tmp_path / ".kata" / "t.yaml"
        no_disco: dict = {}

        def roda(**_kwargs):
            no_disco.update(cli._deserialize(path.read_text(encoding="utf-8")))
            return {"ruff": VerifyResult(ok=True)}

        mock_run_all.side_effect = roda
        cli._step_verify("t", {"task": "t", "done": "x"}, path=path)

        assert no_disco["verify"]["started_at"]
        assert not no_disco["verify"].get("ran_at")

    @patch("kata.cli._confirm", return_value=True)
    @patch("kata.cli.run_all")
    def test_anuncia_cada_papel_antes_de_rodar(self, mock_run_all, _confirm, capsys) -> None:
        def roda(**kwargs):
            kwargs["ao_iniciar"]("pytest")
            return {"pytest": VerifyResult(ok=True)}

        mock_run_all.side_effect = roda
        cli._step_verify("t", {"task": "t", "done": "x"})

        assert "rodando test" in capsys.readouterr().out

    @pytest.mark.parametrize(
        ("verify", "interrompido"),
        [
            ({"started_at": "2026-11-29T10:00:05+00:00"}, True),
            ({"started_at": "2026-11-29T10:00:05+00:00", "ran_at": ""}, True),
            (
                {"started_at": "2026-11-29T10:00:05+00:00", "ran_at": "2026-11-29T10:00:00+00:00"},
                True,
            ),
            (
                {"started_at": "2026-11-29T10:00:00+00:00", "ran_at": "2026-11-29T10:00:05+00:00"},
                False,
            ),
            ({"ran_at": "2026-11-29T10:00:05+00:00"}, False),
            ({"started_at": None}, False),
        ],
    )
    def test_detecta_interrupcao(self, verify: dict, interrompido: bool) -> None:
        assert cli._verify_interrompido(verify) is interrompido

    @patch("kata.cli._detect_scratch_files", return_value=[])
    def test_relatorio_avisa_da_interrupcao(self, _scratch, capsys) -> None:
        data = {
            "status": "draft",
            "verify": {"started_at": "2026-11-29T10:00:05+00:00", "ran_at": ""},
            "artifact": {},
        }
        cli._step_report("t", data)

        assert "não concluído" in capsys.readouterr().out


class TestProgressoDoRunAll:
    """R13-4: `ao_iniciar` é chamado antes de cada execução, e só das que rodam."""

    @patch("kata.verify._run")
    def test_passada_unica_anuncia_lint_e_teste(self, mock_run) -> None:
        from kata.verify import run_all

        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout="TOTAL 100 5 95%", stderr=""
        )
        papeis: list[str] = []
        run_all(ao_iniciar=papeis.append)

        assert papeis == ["ruff", "pytest"]

    @patch("kata.verify._run")
    def test_teste_reprovado_nao_anuncia_coverage(self, mock_run) -> None:
        from kata.config import VerifyConfig
        from kata.verify import run_all

        mock_run.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="1 failed", stderr=""
        )
        papeis: list[str] = []
        cfg = VerifyConfig(profile="declared", test=["npm", "test"], coverage=["npm", "run", "c"])
        run_all(config=cfg, ao_iniciar=papeis.append)

        assert papeis == ["pytest"]


class TestSaidaJson:
    """R13-6: `--json` põe um objeto no stdout e o texto humano no stderr."""

    @staticmethod
    def _roda(argv: list[str], capsys) -> tuple[dict, str, int]:
        import json

        with patch("sys.argv", ["kata", *argv]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        out, err = capsys.readouterr()
        return json.loads(out), err, exc.value.code

    def test_audit(self, repo_git, monkeypatch, capsys) -> None:
        monkeypatch.chdir(repo_git)
        cli._init_task("t")
        capsys.readouterr()

        saida, err, code = self._roda(["--task", "t", "--audit", "--json"], capsys)

        assert saida["mode"] == "audit"
        assert saida["task"] == "t"
        assert saida["phases"] == cli._audit_task(cli._load_task_or_exit(cli._task_path("t")))
        assert saida["exit_code"] == code
        assert "AUDIT" in err

    def test_judge_de_tarefa_nao_aprovada_explica_o_erro(
        self, repo_git, monkeypatch, capsys
    ) -> None:
        monkeypatch.chdir(repo_git)
        cli._init_task("t")
        capsys.readouterr()

        saida, _err, code = self._roda(["--task", "t", "--judge", "--json"], capsys)

        assert code == 1
        assert saida == {
            "mode": "judge",
            "task": "t",
            "error": "tarefa não aprovada (status: draft)",
            "exit_code": 1,
        }

    @patch("kata.cli.judge_task")
    def test_judge_traz_veredito_e_fraudes(self, mock_judge, repo_git, monkeypatch, capsys) -> None:
        from kata.judge import JudgeFraud, JudgeResult

        monkeypatch.chdir(repo_git)
        cli._save_task(cli._task_path("t"), {"task": "t", "status": "approved", "verify": {}})
        mock_judge.return_value = JudgeResult(
            verdict="REFUTED",
            frauds=[JudgeFraud(type="scope_creep", severity="high", description="x")],
        )

        saida, _err, code = self._roda(["--task", "t", "--judge", "--json"], capsys)

        assert code == 1
        assert saida["verdict"] == "REFUTED"
        assert saida["frauds"][0]["type"] == "scope_creep"
        assert saida["blind_spots"] == []

    @patch("kata.cli.run_all")
    def test_check_only(self, mock_run_all, tmp_path, monkeypatch, capsys) -> None:
        monkeypatch.chdir(tmp_path)
        mock_run_all.return_value = {"ruff": VerifyResult(ok=True)}

        saida, _err, code = self._roda(["--check-only", "--json"], capsys)

        assert code == 0
        assert saida["status"] == "approved"
        assert saida["verify"]["ruff_clean"] is True

    def test_json_sem_modo_suportado_e_erro_de_uso(self, capsys) -> None:
        with patch("sys.argv", ["kata", "--plan", "--json"]):
            with pytest.raises(SystemExit) as exc:
                cli.main()
        assert exc.value.code == 2
        assert "--json só vale com" in capsys.readouterr().err


class TestInitSemTerminal:
    """R13-5: `--init` sem terminal cria o template e não inventa fases puladas."""

    def test_template_sem_skips_e_audit_limpo_de_pulos(self, repo_git, monkeypatch, capsys) -> None:
        monkeypatch.chdir(repo_git)
        with patch("kata.cli.sys.stdin") as stdin:
            stdin.isatty.return_value = False
            with patch("sys.argv", ["kata", "--init", "t"]):
                cli.main()

        data = cli._load_task_or_exit(cli._task_path("t"))
        assert data["fit"]["skipped"] is False
        assert data["fit"]["answered"] is False
        assert data["think"]["skipped"] is False
        assert data["base_commit"]
        assert not any(a["status"] == "skipped" for a in cli._audit_task(data))
        assert "preencha `fit` e `think`" in capsys.readouterr().out


class TestDicaDeFerramentaAusente:
    """Custo de adoção: ferramenta ausente vira instrução, não só `❌ não executado`."""

    def test_modulo_ausente_recomenda_o_trio(self, capsys) -> None:
        cli._dica_ferramentas_ausentes(
            {
                "ruff": VerifyResult(ok=False, executed=False, output="/py: No module named ruff"),
                "pytest": VerifyResult(ok=True, output="1 passed"),
            }
        )
        out = capsys.readouterr().out
        assert "não encontrada(s): ruff" in out
        assert "pip install ruff pytest pytest-cov" in out
        assert "pipx inject kata-dev ruff pytest pytest-cov" in out
        assert ".kata/config.yaml" in out

    def test_pytest_sem_pytest_cov_e_reconhecido(self, capsys) -> None:
        saida = "pytest: error: unrecognized arguments: --cov=src"
        cli._dica_ferramentas_ausentes({"coverage": VerifyResult(ok=False, output=saida)})
        assert "não encontrada(s): pytest-cov" in capsys.readouterr().out

    def test_teste_que_falha_nao_gera_dica(self, capsys) -> None:
        cli._dica_ferramentas_ausentes(
            {"pytest": VerifyResult(ok=False, output="FAILED tests/test_x.py::test_a")}
        )
        assert capsys.readouterr().out == ""

    @patch("kata.cli._confirm", return_value=True)
    @patch("kata.cli.run_all")
    def test_step_verify_mostra_a_dica(self, mock_run_all, _confirm, capsys) -> None:
        mock_run_all.return_value = {
            "ruff": VerifyResult(ok=False, executed=False, output="/py: No module named ruff")
        }
        cli._step_verify("t", {"task": "t", "done": "x"})
        assert "💡 Ferramenta(s) de verificação" in capsys.readouterr().out


class TestRenunciaDeRisco:
    """R14-5: a renúncia é decisão declarada — visível no audit e validada."""

    def _data(self, waived) -> dict:
        return {
            "fit": {
                "answered": True,
                "reason": "typo",
                "cycle": "trivial",
                "change": {"band": "T", "risk_flags": ["auth"], "risk_waived": waived},
            },
            "verify": {"success_criteria_met": True, "ruff_clean": True},
        }

    def test_audit_nomeia_a_renuncia_sem_degradar(self) -> None:
        achados = cli._audit_task(self._data([{"flag": "auth", "reason": "NLP"}]))
        fit = next(a for a in achados if a["fase"] == "fit")
        assert fit["status"] == "followed"
        assert "risco auth renunciado: NLP" in fit["risco"]

    def test_audit_sem_renuncia_degrada(self) -> None:
        achados = cli._audit_task(self._data([]))
        fit = next(a for a in achados if a["fase"] == "fit")
        assert fit["status"] == "degraded"

    def test_renuncia_malformada_e_recusada_na_leitura(self) -> None:
        erros = cli._validate_fit_fields(self._data([{"flag": "auth", "reason": ""}]))
        assert any("risk_waived" in e for e in erros)
        assert cli._validate_fit_fields(self._data([{"flag": "auth", "reason": "ok"}])) == []
