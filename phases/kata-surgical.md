---
name: kata-surgical
description: "Fase SURGICAL do ciclo Karpathy (kata). Use quando {{AGENTE}} estiver na fase 3 — validar arquivo por arquivo que cada mudança rastreia direto ao pedido, sem efeitos colaterais. Triggers: SURGICAL, cada linha, arquivo, import, diff, rastrear, efeito colateral."
---

# Skill: kata-surgical

Fase 3 do Karpathy Development Cycle — **SURGICAL**.

## Objetivo

Validar que **cada arquivo alterado** rastreia direto ao pedido/PRD.
Nenhuma mudança deve ser "de passagem" ou "enquanto estou aqui".

> O código cirúrgico toca só o necessário — como um bisturi, não um machado.

## Ferramentas

Para esta fase, use:

- **{{RUN}}**: `git diff --name-only` (ou `--cached` se vazio) para listar arquivos.
- **{{READ}}**: inspecione o diff de cada arquivo suspeito (`git diff <arquivo>` via {{RUN}}).
- **{{SEARCH}}**: busque callers quando uma assinatura mudar.
<!--ifnot:closed_choice_ask-->
- **{{ASK}}** (via `kata-question`): confirme com o usuário se cada arquivo é necessário.
<!--/ifnot-->
<!--if:closed_choice_ask-->
- **{{ASK}}** (via `kata-question`): confirme com o usuário se cada arquivo é necessário — uma pergunta por arquivo se forem poucos (≤4), ou liste todos em texto e peça a lista de exceções se forem muitos.
<!--/if-->
- **{{WRITE}} / {{EDIT}}**: registre o resultado em `.kata/<task>.yaml`.

## Procedimento

### 1. Listar arquivos alterados

Execute (via {{RUN}}):
```bash
git diff --name-only
```

Se vazio (tudo staged):
```bash
git diff --cached --name-only
```

Você terá uma lista de arquivos. Exemplo:
```
app/api/main.py
app/api/dependencies.py
app/api/routers/run.py
tests/unit/test_orchestrator.py
```

### 1.1 Arquivos gerados contam — gere antes de listar

Se você editou `phases/`, rode `make build-skills` **antes** de listar: cada
fase editada produz derivados que fazem parte da mudança.

| Fonte | Derivados |
|---|---|
| `phases/kata-<fase>.md` | `opencode/skills/`, `claude-code/skills/`, `pi/skills/`, `tau/skills/`, `codex/skills/`, `antigravity/skills/` e os espelhos em `src/kata/assets/` |
| `phases/kata.md` | `opencode/agent/kata.md`, a skill `kata` nos demais frontends e os espelhos em `src/kata/assets/` |

`make check-skills` reprova se fonte e gerado divergirem, então os derivados vão
no mesmo commit — e precisam estar em `surgical.files` com `necessary: true`.
Declarar só a fonte custa `scope_creep [high]` e um REFUTED sobre trabalho que
está correto (A18 da revisão estrutural; aconteceu na task A17).

Não escreva a lista de memória. `git diff --name-only` **depois** da geração
mostra exatamente o que precisa ser declarado; a lista de antes omite os
derivados e é a origem do erro.

### 2. Validar cada arquivo

Para **cada arquivo** da lista, **inspecione o diff real** (não apenas o nome) e
pergunte ao usuário:

> "`<arquivo>` — necessário para esta tarefa?"

Registre `true` ou `false` no YAML.

**Critérios de "necessário":**
- O arquivo contém mudança que resolve um FR/bug do escopo
- O arquivo é um teste da mudança feita
- O arquivo é um ajuste de configuração obrigatório (ex: pyproject.toml)

**Sinais de "desnecessário" (questionar):**
- Refactoring não pedido ("enquanto estou aqui, vou limpar isso")
- Reformatação de código fora do escopo (ruff format acidental)
- Remoção de comentários/imports não relacionados
- Adição de type hints em funções não tocadas

### 3. Verificar efeitos colaterais

Para cada arquivo, verifique:
- **Mudança de assinatura**: se uma função mudou assinatura, todos os callers foram atualizados?
  - Use {{SEARCH}} para encontrar chamadas à função alterada.
- **Mudança de schema**: se um modelo mudou, as migrations estão incluídas no diff?
- **Mudança de comportamento**: se a lógica mudou, os testes foram atualizados?
- **Imports novos**: cada import novo é realmente necessário para a mudança?

### 4. Recall Gate — verificar fontes antes de usar de memória

Antes de utilizar qualquer API, endpoint, assinatura de função, chave de
configuração, ou valor que você está escrevendo de memória:

1. **Pare e abra a fonte real** com {{READ}} — o arquivo de documentação, o código-fonte
   da biblioteca, a página de referência, ou o arquivo de configuração real.
2. Se a fonte não estiver acessível, **marque no relatório** que o valor veio
   de memória e não foi verificado (low-confidence).
3. Descobrir ignorância durante a edição re-abre a fase de evidência
   (volte ao código-fonte, à documentação, ou à pergunta ao usuário).

**Sinais de que o recall gate deve disparar:**
- Nome de função/método de biblioteca externa escrito sem abrir a fonte
- Payload de API, endpoint, ou formato de requisição sem consulta à spec
- Chave de configuração, variável de ambiente, ou caminho de arquivo sem
  verificar que existe no código atual
- Valor numérico (timeout, limite, taxa) sem fonte que o justifique

### 5. Verificar imports órfãos

Pergunte:
> "Imports removidos são só os que sua mudança tornou inúteis?"

**Detecção automática** (opcional, via {{RUN}}): consulte `.kata/config.yaml`
e os scripts do projeto para identificar o linter aplicável. Em um projeto
Python que usa Ruff, por exemplo, rode `python -m ruff check --select F401
<caminhos-do-projeto>`. Não use Ruff como fallback em outra linguagem.
Se não houver ferramenta aplicável, revise o diff e registre a limitação.

Se a ferramenta encontrar imports órfãos anteriores à tarefa, não os remova
neste diff.

## Output no YAML

```yaml
surgical:
  files:
    - path: app/api/main.py
      necessary: true
    - path: app/api/dependencies.py
      necessary: true
    - path: tests/unit/test_orchestrator.py
      necessary: true
    - path: app/dashboard/pages/Overview.py
      necessary: false  # refactoring não pedido
  removed_imports_clean: true
  answered: true        # false se a fase foi preenchida com default sem
                        # ninguém responder (modo não-interativo)
  skipped: false        # true só nesse caso — ver orquestrador
  notes: |
    Cada arquivo rastreia direto a um FR do PRD.
    Overview.py removido do diff — refactoring não pertence a esta tarefa.
```

## Princípios

- **Um diff, uma tarefa**: se a mudança não rastreia ao pedido, remova-a
- **Bisturi, não machado**: altera o mínimo de linhas possível
- **Efeito colateral zero**: se sua mudança toca arquivo que não deveria, divida em duas tarefas
- **Atomicidade**: o diff deve ser reviewable em uma sentada
- **Rastreabilidade**: cada arquivo deve poder ser justificado em uma frase: "este arquivo faz X porque Y do PRD"
