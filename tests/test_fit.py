"""Testes para kata.fit — fit gate (diff_stats, is_trivial, classify_route)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from kata.fit import TRIVIAL_MAX_LINES, diff_stats, is_trivial, untracked_stats, window_stats
from kata.verify import MAX_UNTRACKED_FILE_BYTES, changed_files


class TestIsTrivial:
    """Testa is_trivial — detecção de tarefas triviais."""

    def test_trivial_one_file_few_lines(self) -> None:
        assert is_trivial(["src/foo.py"], 5) is True

    def test_trivial_no_files_zero_lines(self) -> None:
        assert is_trivial([], 0) is True

    def test_not_trivial_two_files(self) -> None:
        assert is_trivial(["src/foo.py", "src/bar.py"], 3) is False

    def test_not_trivial_many_lines(self) -> None:
        assert is_trivial(["src/foo.py"], 15) is False

    def test_not_trivial_two_files_many_lines(self) -> None:
        assert is_trivial(["src/foo.py", "src/bar.py"], 20) is False

    def test_edge_10_lines_still_trivial(self) -> None:
        assert is_trivial(["src/foo.py"], 9) is True

    def test_edge_10_lines_not_trivial(self) -> None:
        assert is_trivial(["src/foo.py"], 10) is False


def _numstat(stdout: str, returncode: int = 0) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr="")


@patch("kata.fit.untracked_files", return_value=[])
class TestDiffStats:
    """Testa diff_stats — a lista vem de changed_files (a janela do SURGICAL e
    do JUDGE, B5); aqui só a contagem de linhas pelo `--numstat`."""

    @patch("kata.fit._run")
    @patch("kata.fit.changed_files", return_value=["src/foo.py", "src/bar.py"])
    def test_soma_adicoes_e_remocoes(
        self, mock_changed: MagicMock, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        mock_run.return_value = _numstat("1\t2\tsrc/foo.py\x002\t0\tsrc/bar.py\x00")
        files, lines = diff_stats()
        assert files == ["src/foo.py", "src/bar.py"]
        assert lines == 5
        assert mock_run.call_args.args[0] == ["git", "diff", "HEAD", "--numstat", "-z"]

    @patch("kata.fit._run")
    @patch("kata.fit.changed_files", return_value=[])
    def test_no_changes(
        self, mock_changed: MagicMock, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        assert diff_stats() == ([], 0)
        mock_run.assert_not_called()

    @patch("kata.fit._run")
    @patch("kata.fit.changed_files", return_value=["file.py"])
    def test_numstat_vazio_nao_quebra(
        self, mock_changed: MagicMock, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        mock_run.return_value = _numstat("")
        assert diff_stats() == (["file.py"], 0)

    @patch("kata.fit._run")
    @patch("kata.fit.changed_files", return_value=["fallback.py"])
    def test_head_falha_cai_para_unstaged(
        self, mock_changed: MagicMock, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """CR-010: `git diff HEAD` falha (repo sem commit) → unstaged."""
        mock_run.side_effect = [_numstat("", 128), _numstat("3\t0\tfallback.py\x00")]
        assert diff_stats() == (["fallback.py"], 3)

    @patch("kata.fit._run")
    @patch("kata.fit.changed_files", return_value=["staged.py"])
    def test_unstaged_vazio_cai_para_cached(
        self, mock_changed: MagicMock, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        mock_run.side_effect = [_numstat("", 128), _numstat(""), _numstat("4\t0\tstaged.py\x00")]
        assert diff_stats() == (["staged.py"], 4)

    @patch("kata.fit._run")
    @patch("kata.fit.changed_files", return_value=["img.png"])
    def test_binario_nao_conta_zero(
        self, mock_changed: MagicMock, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        mock_run.return_value = _numstat("-\t-\timg.png\x00")
        assert diff_stats() == (["img.png"], TRIVIAL_MAX_LINES)

    @patch("kata.fit._run")
    @patch("kata.fit.changed_files", return_value=["a.py"])
    def test_linhas_fora_da_lista_nao_contam(
        self, mock_changed: MagicMock, mock_run: MagicMock, mock_untracked: MagicMock
    ) -> None:
        """A lista filtrada (escrituração, artefatos) também filtra as linhas."""
        mock_run.return_value = _numstat("1\t0\ta.py\x00114\t0\t.kata/t.yaml\x00")
        assert diff_stats() == (["a.py"], 1)


class TestUntrackedIsNotInvisible:
    """Prova, com um repo git de verdade, que arquivos novos contam para o
    triviality gate. Mock não serve aqui: o defeito era exatamente o comando
    que nunca era chamado."""

    def test_new_module_is_not_trivial(self, repo_git, tmp_path) -> None:
        """Criar um módulo de 200 linhas aparecia como diff vazio, e o
        triviality gate mandava pular SIMPLIFY, INTENT e SURGICAL."""
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "servico.py").write_text(
            "\n".join(f"def f{i}(): return {i}" for i in range(200)) + "\n", encoding="utf-8"
        )

        files, lines = diff_stats(cwd=tmp_path)

        assert files == ["src/servico.py"]
        assert lines == 200
        assert is_trivial(files, lines) is False

    def test_untracked_counted_alongside_modified(self, repo_git, tmp_path) -> None:
        """Untracked é somado, não usado como fallback: um arquivo modificado
        não pode fazer os novos desaparecerem."""
        (tmp_path / "README.md").write_text("modificado\n", encoding="utf-8")
        (tmp_path / "novo.py").write_text("x = 1\n", encoding="utf-8")

        files, lines = diff_stats(cwd=tmp_path)

        assert sorted(files) == ["README.md", "novo.py"]
        assert lines >= 2

    def test_staged_e_unstaged_sao_unidos(self, repo_git, tmp_path) -> None:
        (tmp_path / "README.md").write_text("staged\n", encoding="utf-8")
        subprocess.run(["git", "add", "README.md"], cwd=tmp_path, check=True)
        (tmp_path / "rastreado.py").write_text("x = 2\n", encoding="utf-8")

        files, lines = diff_stats(cwd=tmp_path)

        assert sorted(files) == ["README.md", "rastreado.py"]
        assert lines >= 2

    def test_single_small_new_file_stays_trivial(self, repo_git, tmp_path) -> None:
        """O gate não pode passar a recusar tudo: um arquivo novo e curto
        continua trivial."""
        (tmp_path / "nota.txt").write_text("uma linha\n", encoding="utf-8")

        files, lines = diff_stats(cwd=tmp_path)

        assert is_trivial(files, lines) is True

    def test_binary_file_counts_as_non_trivial(self, repo_git, tmp_path) -> None:
        """Antes contava 0 linhas, e com um arquivo só isso virava "trivial".
        O que não pode ser lido não pode ser declarado trivial."""
        (tmp_path / "blob.bin").write_bytes(b"\xff\xfe\x00binario")

        files, lines = untracked_stats(cwd=tmp_path)

        assert files == ["blob.bin"]
        assert lines >= TRIVIAL_MAX_LINES
        assert is_trivial(files, lines) is False

    def test_oversized_file_counts_as_non_trivial(self, repo_git, tmp_path) -> None:
        """Grande demais para contar linha por linha, e grande demais para ser
        trivial. Pular — o que o judge faz, porque precisa do conteúdo — daria
        0 linha e reabriria a cegueira do triviality gate."""
        grande = tmp_path / "dados.csv"
        grande.write_text("x,y\n" * 200_000, encoding="utf-8")
        assert grande.stat().st_size > MAX_UNTRACKED_FILE_BYTES

        files, lines = untracked_stats(cwd=tmp_path)

        assert files == ["dados.csv"]
        assert lines >= TRIVIAL_MAX_LINES
        assert is_trivial(files, lines) is False

    def test_oversized_file_is_not_read(self, repo_git, tmp_path, monkeypatch) -> None:
        """A contagem tem de vir do tamanho, não da leitura: ler é justamente
        o que o teto evita."""
        (tmp_path / "dados.csv").write_text("x,y\n" * 200_000, encoding="utf-8")

        def recusa(*args, **kwargs):
            raise AssertionError("arquivo acima do teto não deve ser aberto")

        monkeypatch.setattr(Path, "open", recusa)
        files, lines = untracked_stats(cwd=tmp_path)

        assert files == ["dados.csv"]
        assert lines == TRIVIAL_MAX_LINES


def _commit(repo: Path, mensagem: str) -> str:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", mensagem], cwd=repo, check=True)
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


class TestEscrituracaoForaDaMedida:
    """R14-2: o arquivo da própria tarefa não é trabalho da tarefa.

    Sem exclusão de `.kata/` — o caso normal num projeto-alvo, e justamente o
    que o harness de traps esconde ao escrever `.kata/` no info/exclude.
    """

    def test_task_yaml_e_profile_nao_contam(self, repo_git, tmp_path) -> None:
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "t.yaml").write_text("task: t\n" * 114, encoding="utf-8")
        (tmp_path / ".kata" / "profile.json").write_text("{}\n" * 15, encoding="utf-8")
        (tmp_path / "base.txt").write_text("base alterado\n", encoding="utf-8")

        files, lines = diff_stats(cwd=tmp_path)

        assert files == ["base.txt"]
        assert lines == 2
        assert is_trivial(files, lines) is True

    def test_task_yaml_rastreado_tambem_nao_conta(self, repo_git, tmp_path) -> None:
        """Projeto que versiona `.kata/`: o yaml aparece no `git diff`, não no
        untracked, e precisa do mesmo filtro."""
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "t.yaml").write_text("task: t\n", encoding="utf-8")
        _commit(tmp_path, "tarefa")
        (tmp_path / ".kata" / "t.yaml").write_text("task: t\n" * 80, encoding="utf-8")

        assert diff_stats(cwd=tmp_path) == ([], 0)

    def test_codigo_dentro_de_kata_continua_visivel(self, repo_git, tmp_path) -> None:
        """O filtro é por extensão, não por diretório (mesma doutrina do juiz)."""
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "hook.py").write_text("x = 1\n", encoding="utf-8")

        files, _ = diff_stats(cwd=tmp_path)

        assert files == [".kata/hook.py"]

    def test_artefatos_da_verificacao_nao_inflam_a_proxima_medida(self, repo_git, tmp_path) -> None:
        """Cada VERIFY que roda a suíte deixa `.pyc` e `.coverage`; contados,
        a retentativa subia de faixa e o escalation guard a recusava."""
        (tmp_path / "base.txt").write_text("base alterado\n", encoding="utf-8")
        (tmp_path / "src" / "__pycache__").mkdir(parents=True)
        (tmp_path / "src" / "__pycache__" / "m.cpython-312.pyc").write_bytes(b"\x00\xff")
        (tmp_path / ".coverage").write_bytes(b"\x00sqlite")
        (tmp_path / "src" / "__pycache__" / "guardado.py").write_text("x = 1\n")

        files, lines = diff_stats(cwd=tmp_path)

        assert sorted(files) == ["base.txt", "src/__pycache__/guardado.py"]
        assert lines == 3

    def test_rename_com_edicao_conta_as_linhas_novas(self, repo_git, tmp_path) -> None:
        """Sem `-z`, o numstat dava `a.py => b.py`, que não casava com o
        `b.py` do name-only: 30 linhas novas contavam 0."""
        (tmp_path / "a.py").write_text("".join(f"x{i} = 1\n" for i in range(40)))
        _commit(tmp_path, "a")
        subprocess.run(["git", "mv", "a.py", "b.py"], cwd=tmp_path, check=True)
        with (tmp_path / "b.py").open("a", encoding="utf-8") as fh:
            fh.write("".join(f"y{i} = 1\n" for i in range(30)))
        subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)

        assert diff_stats(cwd=tmp_path) == (["b.py"], 30)


class TestJanelaDaTarefa:
    """R14-1: com `base`, a medida é base_commit..worktree, como no juiz."""

    def test_commit_antes_do_verify_nao_zera_a_medida(self, repo_git, tmp_path) -> None:
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, capture_output=True, text=True
        ).stdout.strip()
        for i in range(8):
            (tmp_path / f"mod{i}.py").write_text(
                "".join(f"X{j} = {j}\n" for j in range(50)), encoding="utf-8"
            )
        _commit(tmp_path, "trabalho")

        assert diff_stats(cwd=tmp_path) == ([], 0)
        files, lines = diff_stats(cwd=tmp_path, base=base)
        assert len(files) == 8
        assert lines == 400

    def test_janela_soma_commitado_e_worktree(self, repo_git, tmp_path) -> None:
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, capture_output=True, text=True
        ).stdout.strip()
        (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
        _commit(tmp_path, "a")
        (tmp_path / "b.py").write_text("b = 1\n", encoding="utf-8")

        files, lines = diff_stats(cwd=tmp_path, base=base)

        assert sorted(files) == ["a.py", "b.py"]
        assert lines == 2

    def test_mesma_lista_do_surgical_e_do_juiz(self, repo_git, tmp_path) -> None:
        """B5: uma janela só — diff_stats não pode divergir de changed_files."""
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, capture_output=True, text=True
        ).stdout.strip()
        (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
        _commit(tmp_path, "a")
        (tmp_path / "base.txt").write_text("mudou\n", encoding="utf-8")
        (tmp_path / "novo.py").write_text("n = 1\n", encoding="utf-8")
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "t.yaml").write_text("task: t\n", encoding="utf-8")

        files, _ = diff_stats(cwd=tmp_path, base=base)

        assert files == changed_files(cwd=tmp_path, base_commit=base)
        assert sorted(files) == ["a.py", "base.txt", "novo.py"]

    def test_base_que_nao_resolve_cai_para_head(self, repo_git, tmp_path) -> None:
        (tmp_path / "base.txt").write_text("outro\n", encoding="utf-8")

        files, lines = diff_stats(cwd=tmp_path, base="deadbeef" * 5)

        assert files == ["base.txt"]
        assert lines == 2


class TestWindowStats:
    """A janela fechada de uma tarefa (replay): só commits, mesma régua."""

    def test_mede_so_os_commits_e_tira_a_escrituracao(self, repo_git, tmp_path) -> None:
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, capture_output=True, text=True
        ).stdout.strip()
        (tmp_path / "a.py").write_text("a = 1\nb = 2\n", encoding="utf-8")
        (tmp_path / ".kata").mkdir()
        (tmp_path / ".kata" / "t.yaml").write_text("task: t\n" * 50, encoding="utf-8")
        end = _commit(tmp_path, "a")
        (tmp_path / "solto.py").write_text("x = 1\n", encoding="utf-8")  # worktree: fora

        assert window_stats(base, end, cwd=tmp_path) == (["a.py"], 2)

    def test_janela_nao_medivel_devolve_none(self, repo_git, tmp_path) -> None:
        base = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=tmp_path, check=True, capture_output=True, text=True
        ).stdout.strip()
        (tmp_path / "a.py").write_text("a = 1\n", encoding="utf-8")
        end = _commit(tmp_path, "a")
        assert window_stats(base, base, cwd=tmp_path) is None
        assert window_stats(base, "deadbeef" * 5, cwd=tmp_path) is None
        # base que não é ancestral do fim (histórico reescrito): o diff traria
        # trabalho alheio, então não mede.
        assert window_stats(end, base, cwd=tmp_path) is None
