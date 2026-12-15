"""Fit gate — classificação e roteamento de tarefas antes do THINK.

Implementa os conceitos de triviality gate e fit gate do fable-method:
1. Identificar tarefas triviais (<=1 arquivo, <10 linhas, sem busca)
2. Classificar a rota da tarefa (code-loop, plan-first, question, research, inference)

Referência: The Fable Method (https://github.com/Sahir619/fable-method),
Karpathy Development Cycle (https://github.com/karpathy).
"""

from __future__ import annotations

from pathlib import Path

from kata.sizing import TRIVIAL_MAX_FILES, TRIVIAL_MAX_LINES
from kata.verify import (
    _commit_exists,
    _is_tool_artifact,
    _run,
    changed_files,
    is_inspectable,
    is_kata_bookkeeping,
    untracked_files,
)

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
    # R14-2: `.kata/<task>.yaml` e `.kata/profile.json` são escrituração do
    # kata, e `.coverage`/`*.pyc`/caches são o que a verificação deixa na
    # árvore — nenhum é trabalho da tarefa (a regra do juiz, R11-3). Contados,
    # uma mudança de 1 linha virava faixa S, e cada VERIFY que rodava a suíte
    # inflava a medida do seguinte até o escalation guard recusar.
    files = [
        f
        for f in untracked_files(cwd=cwd)
        if not is_kata_bookkeeping(f) and not _is_tool_artifact(f)
    ]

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


def _numstat_z(saida: str) -> list[tuple[str, str, str]]:
    """Registros de `git diff --numstat -z`: (adicionadas, removidas, caminho).

    Com `-z` o caminho vem cru (sem aspas C) e o rename vem como campo vazio
    seguido de origem e destino. Sem `-z`, o rename chegava como
    `a.py => b.py` e não casava com o nome que `changed_files()` devolve: um
    rename com 30 linhas novas contava 0 e passava pelo gate trivial.
    O caminho devolvido é o de destino, o mesmo do `--name-only`.
    """
    campos = saida.split("\0")
    registros: list[tuple[str, str, str]] = []
    i = 0
    while i < len(campos):
        partes = campos[i].split("\t", 2)
        i += 1
        if len(partes) != 3:
            continue
        adicionadas, removidas, caminho = partes
        if not caminho:
            # rename/cópia: os dois campos seguintes são origem e destino.
            if i + 1 >= len(campos):
                break
            caminho = campos[i + 1]
            i += 2
        registros.append((adicionadas, removidas, caminho))
    return registros


def _linhas_do_registro(adicionadas: str, removidas: str) -> int:
    """Linhas de um registro do numstat: adições + remoções; binário = TRIVIAL_MAX_LINES."""
    if adicionadas.isdigit() and removidas.isdigit():
        return int(adicionadas) + int(removidas)
    return TRIVIAL_MAX_LINES if adicionadas == "-" else 0


def window_stats(base: str, end: str, cwd: Path | None = None) -> tuple[list[str], int] | None:
    """Tamanho de uma tarefa já fechada: a janela `base..end` entre commits.

    Para o replay do histórico: só commits, sem worktree nem untracked (que
    são o estado de hoje, não o da tarefa). Mesma régua de `diff_stats` —
    adições + remoções, binário = TRIVIAL_MAX_LINES, sem escrituração do kata
    nem artefatos de ferramenta. Devolve None quando a janela não é medível:
    um dos commits não resolve, `end == base`, ou `base` não é ancestral de
    `end` (rebase/histórico reescrito — o diff incluiria trabalho alheio).
    """
    if not base or not end or base == end:
        return None
    if not (_commit_exists(base, cwd=cwd) and _commit_exists(end, cwd=cwd)):
        return None
    if _run(["git", "merge-base", "--is-ancestor", base, end], cwd=cwd).returncode != 0:
        return None
    result = _run(["git", "diff", "--numstat", "-z", base, end], cwd=cwd)
    if result.returncode != 0:
        return None
    files: list[str] = []
    total = 0
    for adicionadas, removidas, caminho in _numstat_z(result.stdout):
        if is_kata_bookkeeping(caminho) or _is_tool_artifact(caminho):
            continue
        files.append(caminho)
        total += _linhas_do_registro(adicionadas, removidas)
    return files, total


def diff_stats(cwd: Path | None = None, base: str | None = None) -> tuple[list[str], int]:
    """Analisa o diff da tarefa e retorna (lista de arquivos, linhas totais).

    A lista de arquivos é `verify.changed_files()` — a mesma janela e os
    mesmos filtros do SURGICAL e do JUDGE (B5): com `base` (o `base_commit`
    da tarefa), `base..worktree`; sem ela, HEAD → unstaged → staged. Contra
    HEAD, um commit feito antes do VERIFY zerava a medida, o escalation guard
    passava e `fit.change` era regravado como 0/0/T (R14-1). A escrituração
    do kata e os artefatos de ferramenta ficam fora (R14-2).

    Linhas são adições + remoções (`--numstat`) da mesma janela, somadas só
    para os arquivos da lista. Binário conta TRIVIAL_MAX_LINES — a doutrina
    de `untracked_stats`: "não consegui olhar" não vira "mudança trivial".

    Args:
        cwd: Diretório de execução. Default: CWD atual.
        base: Commit que abre a janela da tarefa. Default: HEAD.

    Returns:
        Tupla (lista de paths de arquivos alterados, total de linhas alteradas).
    """
    files = changed_files(cwd=cwd, base_commit=base)
    if not files:
        return [], 0

    if base and _commit_exists(base, cwd=cwd):
        result = _run(["git", "diff", "--numstat", "-z", base], cwd=cwd)
    else:
        result = _run(["git", "diff", "HEAD", "--numstat", "-z"], cwd=cwd)
        if result.returncode != 0:
            result = _run(["git", "diff", "--numstat", "-z"], cwd=cwd)
            if not result.stdout.strip():
                result = _run(["git", "diff", "--cached", "--numstat", "-z"], cwd=cwd)

    incluidos = set(files)
    total_lines = sum(
        _linhas_do_registro(adicionadas, removidas)
        for adicionadas, removidas, caminho in _numstat_z(result.stdout)
        if caminho in incluidos
    )

    _, linhas_novas = untracked_stats(cwd=cwd)
    return files, total_lines + linhas_novas


def is_trivial(files: list[str], lines: int) -> bool:
    """Retorna True se a tarefa é trivial: <=1 arquivo e menos de 10 linhas.

    Corresponde ao triviality gate do fable-method. Os limites vêm de
    `kata.sizing`, a mesma fonte usada pelo JUDGE e pelo kata-agile.
    """
    return len(files) <= TRIVIAL_MAX_FILES and lines < TRIVIAL_MAX_LINES
