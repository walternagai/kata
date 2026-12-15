---
name: kata-fit
description: "Fase FIT do ciclo Karpathy (kata). Use quando {{AGENTE}} estiver na fase 0 — classificar a tarefa, aplicar triviality gate e definir a rota antes do THINK. Triggers: FIT, triviality gate, fit gate, classificar tarefa, rotear, plan-first, question, research, inference."
---

# Skill: kata-fit

Fase 0 do Karpathy Development Cycle — **FIT**.

Inspirado no **fit gate** do [The Fable Method](https://github.com/Sahir619/fable-method)
(think → act → prove → grow) e no **Karpathy Development Cycle**.

## Objetivo

Antes de iniciar o ciclo THINK → SIMPLIFY → SURGICAL → VERIFY, classificar
a tarefa para evitar desperdício de rigor em tarefas triviais ou mal-classificadas:

1. **Triviality gate**: a tarefa é trivial? (1 arquivo, <10 linhas, sem busca)
2. **Fit gate**: onde vive a resposta? — code-loop, plan-first, question, research, inference

## Ferramentas

Para esta fase, use:

- **{{RUN}}**: `git diff --stat` e `git diff --name-only` para medir volume do diff.
- **{{ASK}}** (via `kata-question`): classifique a tarefa com o usuário, uma pergunta por vez.
- **{{SEARCH}}**: investigue se a tarefa exige pesquisa no código.
- **{{WRITE}} / {{EDIT}}**: registre a classificação em `.kata/<task>.yaml`.

## Procedimento

### 1. Triviality gate

Execute (via {{RUN}}):
```bash
git diff --stat          # unstaged
git diff --name-only
```

Se ambos vazios:
```bash
git diff --cached --stat # staged
git diff --cached --name-only
```

**Critério de trivialidade** (todos precisam ser verdade):
- Apenas **1 arquivo** alterado
- Menos de **10 linhas** totais de alteração
- **Nenhum novo comportamento** (só correção de typo, rename local, ajuste de comentário)
- Você já sabe exatamente o que mudar **sem precisar pesquisar**

Esses limites são a faixa **C-T** de `kata.sizing`; a faixa **C-S** começa
em 2 arquivos ou 10 linhas e é a fronteira do `kata-agile` (até 5
arquivos/200 linhas).

Se você tratar uma mudança de 2–5 arquivos/até 200 linhas como
**trivial-borda** (por exemplo, recriar um ambiente ou ajustar vários
placeholders sem mudar comportamento), registre explicitamente
`fit.trivial: true`, `fit.trivial_kind: borda` e um `fit.reason` que
justifique a decisão. Sem `trivial_kind: borda`, o JUDGE só aceita a faixa
C-T (1 arquivo/<10 linhas), mesmo que `surgical.files` esteja preenchido.

Caminhos de auth, migração/schema, deploy/infra ou contrato de API entram em
`fit.change.risk_flags` e **forçam** o ciclo completo, independentemente do
tamanho. Ação irreversível exige AUTH; risco alto exige `--judge`. O VERIFY
recusa uma tarefa curta que carregue essas flags.

A detecção é por nome de caminho: `.github/workflows/` e `.env*` contam como
deploy, e documentação (`.md`, `.rst`, `.txt`, `.adoc`) não carrega flag. Se
uma flag for falso positivo (por exemplo, `src/nlp/token_count.py` lido como
auth), **pergunte ao usuário** e, com o aval dele, registre a renúncia em
`fit.change.risk_waived: [{flag: auth, reason: "<por quê>"}]`. A flag
continua em `risk_flags`; a renúncia aparece no VERIFY, no `--report` e no
`--audit` — e o JUDGE a lista no veredito (`risk_claim`, achado baixo) para
que o CI a veja. Não renuncie risco real para caber na rota curta — escale.

A medida usa a janela `base_commit..worktree`. Arquivos que só commits
carimbados por **outras** tarefas aprovadas tocaram (o `approved_commit` de
uma vizinha aberta no mesmo `base_commit`) saem da medida — a regra A24 do
juiz — e cada um aparece como "subtraído da medida" e em
`fit.change.neighbor_subtracted`. Arquivo também alterado na árvore de
trabalho, ou tocado por commit sem carimbo, continua contando.

`fit.task_profile` registra `kind`, `novelty`, `coupling` e `criticality`;
`fit.quality_bar` e `fit.confidence` completam a decisão. O FIT preenche
defaults conservadores (`feature`, `medium`, `local`, `normal`, `medium`),
mas o usuário/agente deve ajustar `kind` e `criticality` quando souber mais.
Valores fora do enum são recusados.

Se trivial:
> Faça a mudança, confirme com a verificação óbvia
> (re-leia o span alterado, ou rode o comando/lint que a mudança afeta),
> e reporte em **uma ou duas frases**.
> Pule THINK/SIMPLIFY/SURGICAL — vá direto ao VERIFY.

### 2. Fit gate — Classificar a rota

O FIT calcula `recommended_cycle` e `recommended_reason` a partir de
contexto, faixa da mudança, risco e capacidade de verificação, mas **não
troca a skill sozinho**: o usuário escolhe a rota, e `cycle` registra a
escolha efetiva. Divergência entre recomendação e escolha fica no YAML para
o `--audit` comparar.

<!--ifnot:closed_choice_ask-->
Pergunte ao usuário (ou classifique baseado no contexto):
<!--/ifnot-->
<!--if:closed_choice_ask-->
Pergunte ao usuário (ou classifique baseado no contexto). Como são 5
rotas nomeadas — acima do limite de 4 opções do {{ASK}} — prefira
listar as opções em texto e perguntar em texto livre, ou use
{{ASK}} com as 4 rotas mais comuns e deixe `inference` acessível
via "Other":
<!--/if-->

| Rota | Quando usar | O que fazer |
|------|-------------|-------------|
| **code-loop** | Tarefa de código padrão com fontes acessíveis | Ciclo completo: THINK → SIMPLIFY → SURGICAL → VERIFY |
| **plan-first** | Escopo ambíguo, ação irreversível, ou usuário pediu plano | Rode THINK, entregue um plano, PARE e aguarde aprovação |
| **question** | "Por que X está lento?", "O que você acha de Y?" | Diagnostique, não mude nada. Entregue achados + recomendação |
| **research** | Técnica/API que você não conhece | Pesquise primeiro (documentação, código fonte), depois rode code-loop |
| **inference** | Resposta vive só na sua inferência | Admita baixa confiança. Não finja rigor. Pergunte ao usuário ou marque como low-confidence |

**Critérios de "plan-first":**
- Escopo ambíguo: você pode imaginar dois entregáveis diferentes que o usuário pode querer
- Ação irreversível: push, publish, send, deploy, delete dados compartilhados
- Usuário explicitamente pediu um plano

### 3. Registrar no YAML

Se `base_commit` ainda não estiver gravado na tarefa, registre o HEAD atual
do git (`git rev-parse HEAD` via {{RUN}}) nessa chave. É o ponto de
comparação que o JUDGE usa depois — sem ele, o JUDGE só enxerga diff
não commitado.

```yaml
status: draft
base_commit: "a1b2c3d..."
fit:
  trivial: false
  route: code-loop     # code-loop | plan-first | question | research | inference
  reason: "Feature request com escopo bem definido"
  answered: false
  skipped: false       # true só se a fase foi preenchida com default sem
                       # ninguém responder (modo não-interativo)
```

## Complementaridade com fable-method

O FIT gate do kata é equivalente à combinação de **triviality gate** + **fit gate**
do fable-method (Steps 0-3). A diferença principal:

- **fable-method**: o fit gate é implícito no fluxo do agente, sem CLI
- **kata**: o fit gate é explícito tanto no CLI (`--plan`, `--check-only`)
  quanto em todos os frontends do kata

Para tarefas que o kata não cobre (marketing, research, data analysis, devops),
consulte os domain adapters do [The Fable Method](https://github.com/Sahir619/fable-method).

## Princípios

- **Proporcionalidade**: tarefas triviais não merecem o ciclo completo
- **Honestidade**: se a resposta é só inferência, diga — não finja rigor
- **Roteamento explícito**: toda tarefa tem uma rota; rota default é code-loop
- **Não-binário**: question não vira code-loop, research não vira inference
