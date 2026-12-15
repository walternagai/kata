"""Testes para kata.fit — fit gate (diff_stats, is_trivial, classify_route)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from kata.fit import (
    TRIVIAL_MAX_LINES,
    diff_stats,
    diff_stats_detail,
    is_trivial,
    untracked_stats,
    window_stats,
    window_stats_detail,
)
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


def _head(repo: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _carimba(repo: Path, nome: str, base: str, teto: str, campo_task: str | None = None) -> None:
    """Grava `.kata/<nome>.yaml` aprovado com `approved_commit: teto`."""
    kata = repo / ".kata"
    kata.mkdir(exist_ok=True)
    (kata / f"{nome}.yaml").write_text(
        f"task: {campo_task or nome}\nstatus: approved\n"
        f"base_commit: {base}\napproved_commit: {teto}\n",
        encoding="utf-8",
    )


def _modulos(repo: Path, prefixo: str, n: int = 8, linhas: int = 50) -> None:
    for i in range(n):
        (repo / f"{prefixo}{i}.py").write_text(
            "".join(f"V{j} = {j}\n" for j in range(linhas)), encoding="utf-8"
        )


class TestVizinhasCarimbadas:
    """R15-1/R15-2: a janela base..worktree não conta o trabalho carimbado das
    tarefas vizinhas — a regra A24 do juiz (window_scope, eval s24) aplicada à
    medida do FIT/VERIFY e do replay."""

    def _vizinha(self, repo: Path) -> str:
        """task-a e task-b abrem no mesmo base; task-a commita 8×50 e carimba."""
        (repo / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        base = _commit(repo, "m")
        _modulos(repo, "viz")
        _carimba(repo, "task-a", base, _commit(repo, "vizinha"))
        return base

    def test_trabalho_da_vizinha_sai_com_atribuicao(self, repo_git, tmp_path) -> None:
        base = self._vizinha(tmp_path)
        (tmp_path / "m.py").write_text("def f():\n    return 2\n", encoding="utf-8")

        files, lines, saem = diff_stats_detail(cwd=tmp_path, base=base, task="task-b")

        assert files == ["m.py"]
        assert lines == 2
        assert sorted(saem) == [f"viz{i}.py" for i in range(8)]
        assert {tarefa for _, tarefa in saem.values()} == {"task-a"}

    def test_sem_nome_da_tarefa_nada_sai(self, repo_git, tmp_path) -> None:
        """Sem saber qual carimbo é o próprio, medir a mais é o lado seguro."""
        base = self._vizinha(tmp_path)
        files, lines = diff_stats(cwd=tmp_path, base=base)
        assert len(files) == 8
        assert lines == 400

    def test_arquivo_tambem_mudado_na_arvore_fica(self, repo_git, tmp_path) -> None:
        base = self._vizinha(tmp_path)
        (tmp_path / "viz0.py").write_text("V0 = 99\n", encoding="utf-8")

        files, _, saem = diff_stats_detail(cwd=tmp_path, base=base, task="task-b")

        assert files == ["viz0.py"]
        assert "viz0.py" not in saem

    def test_commit_sem_carimbo_nao_e_subtraido(self, repo_git, tmp_path) -> None:
        base = self._vizinha(tmp_path)
        _modulos(tmp_path, "solto", n=2, linhas=3)
        _commit(tmp_path, "sem dono")

        files, _, saem = diff_stats_detail(cwd=tmp_path, base=base, task="task-b")

        assert files == ["solto0.py", "solto1.py"]
        assert all(not f.startswith("solto") for f in saem)

    def test_arquivo_tocado_por_vizinha_e_por_commit_sem_dono_fica(
        self, repo_git, tmp_path
    ) -> None:
        base = self._vizinha(tmp_path)
        (tmp_path / "viz1.py").write_text("V = 0\n", encoding="utf-8")
        _commit(tmp_path, "sem dono no arquivo da vizinha")

        files, _, _ = diff_stats_detail(cwd=tmp_path, base=base, task="task-b")

        assert files == ["viz1.py"]

    def test_o_proprio_carimbo_nao_subtrai_o_proprio_trabalho(self, repo_git, tmp_path) -> None:
        """O carimbo da própria tarefa — mesmo com `task:` divergente do nome do
        arquivo — nunca tira o trabalho dela da medida."""
        base = _head(tmp_path)
        _modulos(tmp_path, "meu", n=3, linhas=4)
        _carimba(tmp_path, "task-b", base, _commit(tmp_path, "meu"), campo_task="renomeada")

        files, lines, saem = diff_stats_detail(cwd=tmp_path, base=base, task="task-b")

        assert len(files) == 3
        assert lines == 12
        assert saem == {}

    def test_window_stats_subtrai_a_vizinha_do_replay(self, repo_git, tmp_path) -> None:
        base = self._vizinha(tmp_path)
        (tmp_path / "m.py").write_text("def f():\n    return 2\n", encoding="utf-8")
        teto = _commit(tmp_path, "task-b")

        assert window_stats(base, teto, cwd=tmp_path, task="task-b") == (["m.py"], 2)
        medida = window_stats_detail(base, teto, cwd=tmp_path, task="task-b")
        assert medida is not None
        assert len(medida[2]) == 8
        # Sem nome, a régua antiga: tudo conta.
        assert window_stats(base, teto, cwd=tmp_path) is not None
        assert len(window_stats(base, teto, cwd=tmp_path)[0]) == 9


class TestCarimboCompartilhado:
    """Tarefas commitadas juntas carimbam o MESMO commit (285 no acervo). O
    commit não pode ser "vizinho" de nenhuma delas."""

    def test_commit_carimbado_por_duas_nao_subtrai_nenhuma(self, repo_git, tmp_path) -> None:
        base = _head(tmp_path)
        _modulos(tmp_path, "junto", n=3, linhas=2)
        sha = _commit(tmp_path, "a e b juntas")
        _carimba(tmp_path, "a", base, sha)
        _carimba(tmp_path, "b", base, sha)

        for tarefa in ("a", "b"):
            medida = window_stats_detail(base, sha, cwd=tmp_path, task=tarefa)
            assert medida is not None
            assert (len(medida[0]), medida[1], medida[2]) == (3, 6, {}), tarefa
            files, _, saem = diff_stats_detail(cwd=tmp_path, base=base, task=tarefa)
            assert (len(files), saem) == (3, {}), tarefa

    def test_o_teto_da_janela_nunca_e_vizinho(self, repo_git, tmp_path) -> None:
        """Mesmo carimbado só por outra tarefa, o commit que fecha a janela
        medida é o da tarefa medida."""
        base = _head(tmp_path)
        _modulos(tmp_path, "meu", n=2, linhas=2)
        sha = _commit(tmp_path, "meu")
        _carimba(tmp_path, "outra", base, sha)

        assert window_stats(base, sha, cwd=tmp_path, task="minha") == (
            ["meu0.py", "meu1.py"],
            4,
        )


class TestUntrackedListadoUmaVez:
    """R15-6: diff_stats lista os untracked uma vez e reusa a lista."""

    def test_uma_chamada_por_medida(self, repo_git, tmp_path) -> None:
        (tmp_path / "novo.py").write_text("x = 1\n", encoding="utf-8")
        from kata import fit, verify

        with (
            patch.object(fit, "untracked_files", wraps=fit.untracked_files) as no_fit,
            patch.object(verify, "untracked_files", wraps=verify.untracked_files) as no_verify,
        ):
            files, lines = diff_stats(cwd=tmp_path)

        assert files == ["novo.py"]
        assert lines == 1
        # As duas rotas de listagem: a do fit e a de changed_files em verify.
        assert no_fit.call_count + no_verify.call_count == 1
