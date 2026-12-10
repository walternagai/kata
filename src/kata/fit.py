"""Fit gate — classificação e roteamento de tarefas antes do THINK.

Implementa os conceitos de triviality gate e fit gate do fable-method:
1. Identificar tarefas triviais (<=1 arquivo, <10 linhas, sem busca)
2. Classificar a rota da tarefa (code-loop, plan-first, question, research, inference)

Referência: The Fable Method (https://github.com/Sahir619/fable-method),
Karpathy Development Cycle (https://github.com/karpathy).
"""

from __future__ import annotations

import re
from pathlib import Path

from kata.sizing import TRIVIAL_MAX_FILES, TRIVIAL_MAX_LINES
from kata.verify import _run, is_inspectable, untracked_files

# Reexportado de `kata.sizing` para os testes e para quem já importava daqui.
# A fonte única é sizing.py; não recrie a constante neste módulo.


def untracked_stats(cwd: Path | None = None) -> tuple[list[str], int]:
    """Arquivos novos ainda não rastreados, e quantas linhas trazem.

    `git diff` — unstaged, staged, contra commit, qualquer forma — é cego a
    arquivos que nunca entraram no índice. Sem isto, uma tarefa que só cria
    arquivos aparecia como diff vazio e o triviality gate a classificava
    como trivial, pulando SIMPLIFY, INTENT e SURGICAL.

    As linhas são contadas sem carregar o arquivo inteiro na memória.

    Arquivo que não pode ser lido — grande demais (ver
    verify.MAX_UNTRACKED_FILE_BYTES) ou binário — conta como TRIVIAL_MAX_LINES,
    o suficiente para reprovar o triviality gate. Contar zero, que é o que
    acontecia antes, faria "não consegui olhar" virar "mudança trivial" e o
    ciclo pularia SIMPLIFY, INTENT e SURGICAL exatamente onde há menos
    evidência para confiar.
    """
    base = cwd or Path.cwd()
    files = untracked_files(cwd=cwd)

    total = 0
    for f in files:
        caminho = base / f
        if not is_inspectable(caminho):
            total += TRIVIAL_MAX_LINES
            continue
        try:
            with caminho.open(encoding="utf-8") as fh:
                total += sum(1 for _ in fh)
        except (OSError, UnicodeDecodeError):
            total += TRIVIAL_MAX_LINES
    return files, total


def diff_stats(cwd: Path | None = None) -> tuple[list[str], int]:
    """Analisa o diff git atual e retorna (lista de arquivos, linhas totais).

    Tenta o diff contra HEAD para incluir alterações staged e unstaged de uma
    vez. Em repositório sem commit, cai para unstaged e staged. Arquivos
    untracked são somados sempre, e não como último fallback.

    Args:
        cwd: Diretório de execução. Default: CWD atual.

    Returns:
        Tupla (lista de paths de arquivos alterados, total de linhas alteradas).
    """
    result = _run(["git", "diff", "HEAD", "--name-only"], cwd=cwd)
    files_text = result.stdout.strip()
    cmd_stat = ["git", "diff", "HEAD", "--stat"]

    if result.returncode != 0:
        result = _run(["git", "diff", "--name-only"], cwd=cwd)
        files_text = result.stdout.strip()
        cmd_stat = ["git", "diff", "--stat"]

    if result.returncode != 0 or not files_text:
        result = _run(["git", "diff", "--cached", "--name-only"], cwd=cwd)
        files_text = result.stdout.strip()
        cmd_stat = ["git", "diff", "--cached", "--stat"]

    files = [f for f in files_text.split("\n") if f.strip()]

    result = _run(cmd_stat, cwd=cwd)
    total_lines = 0
    for line in result.stdout.split("\n"):
        m = re.search(r"\|\s*(\d+)", line)
        if m:
            total_lines += int(m.group(1))

    novos, linhas_novas = untracked_stats(cwd=cwd)
    vistos = set(files)
    files += [f for f in novos if f not in vistos]

    return files, total_lines + linhas_novas


def is_trivial(files: list[str], lines: int) -> bool:
    """Retorna True se a tarefa é trivial: <=1 arquivo e menos de 10 linhas.

    Corresponde ao triviality gate do fable-method. Os limites vêm de
    `kata.sizing`, a mesma fonte usada pelo JUDGE e pelo kata-agile.
    """
    return len(files) <= TRIVIAL_MAX_FILES and lines < TRIVIAL_MAX_LINES
