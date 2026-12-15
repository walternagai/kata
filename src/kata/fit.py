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
    neighbor_subtractions,
    stamps_by_commit,
    untracked_files,
)

# Reexportado de `kata.sizing` para os testes e para quem já importava daqui.
# A fonte única é sizing.py; não recrie a constante neste módulo.


def untracked_stats(
    cwd: Path | None = None, untracked: list[str] | None = None
) -> tuple[list[str], int]:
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
    # R15-6: `untracked` é a lista que o chamador já tem — o diff_stats não
    # precisa listar a árvore duas vezes.
    brutos = untracked if untracked is not None else untracked_files(cwd=cwd)
    files = [f for f in brutos if not is_kata_bookkeeping(f) and not _is_tool_artifact(f)]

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


def _sem_vizinhas(
    stamps: dict[str, list[str]] | None,
    task: str | None,
    cwd: Path | None,
    own_end: str | None = None,
) -> dict[str, str]:
    """Carimbos das OUTRAS tarefas: `sha → vizinha`.

    O próprio trabalho nunca é subtraído: sai todo commit que a própria tarefa
    carimbou — mesmo que outra o tenha carimbado junto — e o teto da janela
    (`own_end`), que é o commit que fecha a tarefa medida. Sem `task` não há
    como saber qual carimbo é o próprio: nenhum subtrai (medir a mais é o
    lado seguro).
    """
    if not task:
        return {}
    mapa = stamps_by_commit(cwd) if stamps is None else stamps
    return {
        sha: nomes[0]
        for sha, nomes in mapa.items()
        if nomes and task not in nomes and sha != own_end
    }


# arquivo → (commit carimbado, tarefa vizinha que o carimbou)
Subtracoes = dict[str, tuple[str, str]]


def neighbor_notes(subtracted: Subtracoes) -> list[dict[str, str]]:
    """Forma gravável/imprimível das subtrações: `[{path, commit, task}]`, ordenada."""
    return [
        {"path": arquivo, "commit": sha[:7], "task": vizinha}
        for arquivo, (sha, vizinha) in sorted(subtracted.items())
    ]


def window_stats(
    base: str,
    end: str,
    cwd: Path | None = None,
    task: str | None = None,
    stamps: dict[str, list[str]] | None = None,
) -> tuple[list[str], int] | None:
    """`window_stats_detail` sem as subtrações — para quem só quer o tamanho."""
    medida = window_stats_detail(base, end, cwd=cwd, task=task, stamps=stamps)
    return None if medida is None else (medida[0], medida[1])


def window_stats_detail(
    base: str,
    end: str,
    cwd: Path | None = None,
    task: str | None = None,
    stamps: dict[str, list[str]] | None = None,
) -> tuple[list[str], int, Subtracoes] | None:
    """Tamanho de uma tarefa já fechada: a janela `base..end` entre commits.

    Para o replay do histórico: só commits, sem worktree nem untracked (que
    são o estado de hoje, não o da tarefa). Mesma régua de `diff_stats` —
    adições + remoções, binário = TRIVIAL_MAX_LINES, sem escrituração do kata
    nem artefatos de ferramenta. Devolve None quando a janela não é medível:
    um dos commits não resolve, `end == base`, ou `base` não é ancestral de
    `end` (rebase/histórico reescrito — o diff incluiria trabalho alheio).

    Arquivos tocados só por commits carimbados por tarefas vizinhas saem
    (R15-2): 487 de 1.072 tarefas do replay compartilhavam `base_commit` e
    mediam o trabalho das vizinhas. `stamps` evita reler `.kata/` a cada
    tarefa quando o chamador (replay) já leu.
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
    registros = [
        registro
        for registro in _numstat_z(result.stdout)
        if not is_kata_bookkeeping(registro[2]) and not _is_tool_artifact(registro[2])
    ]
    vizinhas = _sem_vizinhas(stamps, task, cwd, own_end=end)
    saem = neighbor_subtractions([r[2] for r in registros], base, end, vizinhas, cwd=cwd)
    files = [caminho for _, _, caminho in registros if caminho not in saem]
    total = sum(_linhas_do_registro(a, r) for a, r, caminho in registros if caminho not in saem)
    return files, total, saem


def diff_stats(
    cwd: Path | None = None, base: str | None = None, task: str | None = None
) -> tuple[list[str], int]:
    """`diff_stats_detail` sem as subtrações — (arquivos, linhas)."""
    files, lines, _ = diff_stats_detail(cwd=cwd, base=base, task=task)
    return files, lines


def diff_stats_detail(
    cwd: Path | None = None, base: str | None = None, task: str | None = None
) -> tuple[list[str], int, Subtracoes]:
    """Analisa o diff da tarefa: (arquivos, linhas totais, subtrações de vizinhas).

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
        task: Stem do arquivo da tarefa (`.kata/<task>.yaml`) — a chave dos
            carimbos, não o campo `task:` do YAML, que pode divergir e faria o
            carimbo da própria tarefa subtrair o próprio trabalho. Com `base`,
            arquivos que só commits carimbados por OUTRAS tarefas tocaram saem
            da medida (R15-1, a regra A24 do juiz); sem isso, a janela ancorada
            contava o trabalho das vizinhas e recusava rota curta honesta.

    Returns:
        (paths alterados, total de linhas alteradas, subtrações). Subtração
        nunca é calada: o chamador grava e imprime `neighbor_notes()`.
    """
    novos = untracked_files(cwd=cwd)
    files = changed_files(cwd=cwd, base_commit=base, untracked=novos)
    if not files:
        return [], 0, {}

    saem: Subtracoes = {}
    if base and _commit_exists(base, cwd=cwd):
        candidatos = neighbor_subtractions(
            files, base, "HEAD", _sem_vizinhas(None, task, cwd), cwd=cwd
        )
        if candidatos:
            # O que mudou na árvore de trabalho é desta tarefa, mesmo que uma
            # vizinha também tenha tocado o arquivo antes.
            na_arvore = set(changed_files(cwd=cwd, untracked=novos))
            saem = {f: v for f, v in candidatos.items() if f not in na_arvore}
            files = [f for f in files if f not in saem]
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

    _, linhas_novas = untracked_stats(cwd=cwd, untracked=novos)
    return files, total_lines + linhas_novas, saem


def is_trivial(files: list[str], lines: int) -> bool:
    """Retorna True se a tarefa é trivial: <=1 arquivo e menos de 10 linhas.

    Corresponde ao triviality gate do fable-method. Os limites vêm de
    `kata.sizing`, a mesma fonte usada pelo JUDGE e pelo kata-agile.
    """
    return len(files) <= TRIVIAL_MAX_FILES and lines < TRIVIAL_MAX_LINES
