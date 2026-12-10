---
name: kata-agile
description: "Orquestrador alternativo de ciclo curto — FIT → THINK → DECLARE → VERIFY → REPORT (5 fases, 4 interações). Selecione APENAS quando o usuário pedir `kata-agile` pelo nome. Para 'tarefa pequena', 'antes de commitar' ou qualquer pedido genérico de qualidade, use o ciclo completo `kata`: a escolha entre ciclo curto e completo é dele, medida no FIT, não desta descrição. Triggers: kata-agile (somente por nome explícito)."
---
<!-- Gerado por scripts/build_skills.py a partir de phases/kata-agile.md. Não edite aqui. -->

# Skill: kata-agile — o ciclo curto

Este é um **orquestrador alternativo** ao `kata`. Ele percorre cinco fases e
quatro interações com o usuário. O ciclo completo `kata` continua existindo, e a
tarefa escala para ele quando um dos gatilhos da seção **Quando não usar**
dispara.

**Ele não se escolhe sozinho.** A descrição acima não anuncia "tarefa
pequena": quem decide abrir uma tarefa em ciclo curto é o usuário, pedindo
`kata-agile` pelo nome. A alternativa — deixar a descrição disputar o gatilho
do ciclo completo `kata` ("antes de commitar", "garantir qualidade") — fazia o modelo
desviar tarefa grande para o ciclo curto sem ninguém escolher, e o gatilho de
escalonamento só roda **depois** de a skill já ter sido escolhida.

O que encurta é a **conversa**, não a verificação. Lint, teste e coverage
rodam de verdade, pelo CLI, e o resultado é gravado na tarefa. Um ciclo curto
que não verifica nada não é o kata-agile — é o `--check-only`.

## As cinco fases

```
FIT → THINK → DECLARE → VERIFY → REPORT
```

| Fase | Interação | O que grava em `.kata/<task>.yaml` |
|------|-----------|-----------------------------------|
| FIT | 1 pergunta: rota, trivialidade e gatilho de escalonamento | `fit.*`, `base_commit` |
| THINK | 2 perguntas: problema e critério `done` | `think.problem`, `done` |
| DECLARE | 1 declaração: arquivos, alinhamento código/teste/spec, minimalidade | `surgical.files[]`, `intent.*`, `simplify.*` |
| VERIFY | 1 confirmação: o critério `done` está satisfeito? | `verify.*`, `status` |
| REPORT | 0 ou 1: houve defeito corrigido? | `artifact.*`, `twins.*` |

As fases **SIMPLIFY**, **INTENT** e **SURGICAL** não desapareceram: elas
viraram uma declaração única na fase DECLARE, e continuam gravando as mesmas
chaves — que são as que o `--judge` lê. O **TWIN CHECK** virou uma pergunta
dentro do REPORT. O **ARTIFACT** também: o cálculo das linhas devidas tem de
continuar rodando (ver §"REPORT"), porque é ele que arma a checagem de AUTH
do juiz.

## Preflight

Antes de começar, confirme a instalação com `exec_command`:

```bash
kata --doctor codex
```

Exit 1 é instalação **parcial** de skill obrigatória — pare e peça ao usuário
`kata --install codex`. O `kata-agile` em si é **opcional** no doctor: se a
mensagem for só `ℹ️ skill de fase opcional faltando`, a instalação está sadia
e você está lendo esta skill, então ela existe.

Se a skill de uma fase não carregar com `exec_command` (leia o `SKILL.md` indicado no índice de skills), **não improvise** o
conteúdo dela: consulte o orquestrador `kata`, seção "Contrato mínimo de cada
fase", acrescente o nome a `preflight.skills_missing` e diga no relatório.

Faça perguntas no chat, uma por turno. Aguarde a resposta explícita do
usuário antes de continuar; não presuma confirmação no modo não interativo.

## Quando não usar — gatilho de escalonamento

Avalie no FIT e **reavalie no DECLARE** (o diff só existe depois do código).
Qualquer item abaixo manda a tarefa para o ciclo completo `kata`:

1. diff acima de **5 arquivos** ou **200 linhas** adicionadas — o limite
   C-S/C-M da régua de dimensionamento (`kata.sizing`);
2. `domain != coding` (devops, research, data-analysis, docs);
3. **ação irreversível** — push, deploy, publish, migração de dados: AUTH
   vive no ciclo completo;
4. **VERIFY reprovou uma vez** — a segunda tentativa roda no ciclo completo;
5. `fit.trivial: true` com diff acima da faixa aceita — T (1 arquivo/<10
   linhas) para `trivial_kind: strict`, S (5 arquivos/200 linhas) para
   `borda`: escalar evita um `REFUTED` previsível.

O gatilho é **medido**, nunca "o agente achou melhor". Escalar não é falha do
ciclo curto — é o ciclo curto funcionando.

### Contrato de aceitação

A rota curta começa barata e só termina quando o **sinal de aceitação**
confirma que ela bastou:

- **sinal:** `kata --verify-task <task> --criterion-met` (o CLI grava
  lint/teste/coverage e o resultado na tarefa);
- **stop rule:** pare quando o sinal passa, o diff ficou em C-S e nenhum
  promotor de risco apareceu;
- **escalada:** se o sinal falhar, o diff passar de 5 arquivos/200 linhas, o
  domínio não for `coding`, houver ação irreversível ou
  `fit.change.risk_flags` trouxer auth/schema/deploy/API/infra, pare e
  entregue ao ciclo completo com o que já está gravado;
- **não escale** por tamanho previsto, autoavaliação ou "parece complexo".

`fit.acceptance_signal` registra o sinal; `fit.verification_depth` registra
a profundidade (`smoke`, `targeted`, `full`, `adversarial`). O audit marca
`degraded` quando uma mudança M/L/XL foi roteada como trivial/agile.

O gate `kata --verify-task` recalcula o diff antes de rodar e recusa a rota
curta se a faixa subiu para M/L/XL; a mensagem manda para o ciclo completo.
A reavaliação não depende só do DECLARE: o VERIFY também é uma barreira.

## Fase 1: FIT

Carregue `kata-fit` com `exec_command` (leia o `SKILL.md` indicado no índice de skills) e siga-o. Diferença em relação ao ciclo
completo: você faz **uma** pergunta, e ela cobre rota, trivialidade e
escalonamento.

Se a tarefa ainda não existir, crie-a com `kata --init <task>` via `exec_command`:
ele grava `base_commit` e a âncora de baseline (sem terminal, deixa FIT e
THINK por responder, sem marcá-los como pulados). Sem `base_commit`, o
`--judge` não tem piso de comparação.

Se a rota for `question`, `plan-first` ou `research`: **saia do kata-agile**.
As rotas são `code-loop | plan-first | question | research | inference` — só
`code-loop` segue para as cinco fases. As outras têm contrato próprio
(`kata-question`, `--plan`, pesquisa antes de agir) e não ganham nada com o
ciclo curto. `inference` é baixa confiança: diga isso ao usuário e não finja
rigor.

No FIT do ciclo curto, grave também o contrato: `fit.cycle: agile`,
`fit.acceptance_signal: verify-task`, `fit.verification_depth: targeted` e
`fit.phase_set: [fit, think, declare, verify, report]`. Se o DECLARE
estourar C-S ou um promotor de risco aparecer, atualize `fit.cycle` para
`full` e escale.

## Fase 2: THINK

Carregue `kata-think` com `exec_command` (leia o `SKILL.md` indicado no índice de skills) e pergunte **duas** coisas, uma por
vez:

1. "Qual o problema exato, em uma frase?"
2. "O que é 'pronto'? (critério verificável + como confirmo)"

Assumptions, alternativas e unknowns são **opcionais** aqui: registre-os se o
usuário os der, mas não bloqueie a fase para obtê-los. O audit cobra
`think.problem`; o `done` é o que o VERIFY confronta depois.

Grave `think.problem`, `think.assumptions` (se houver), `done` e
`think.answered: true`. Atualize `status: think-complete`.

O `done` é declarado **antes** da evidência — é isso que impede o critério de
ser escrito depois do resultado para caber nele.

## Fase 3: DECLARE

Executada **depois** do código pronto. Rode `git diff --name-only` (e
`git diff --cached --name-only` se houver staged) com `exec_command` e faça **uma**
declaração ao usuário, cobrindo os três pontos:

```
Vou declarar o que mudou. Para cada arquivo: por que ele é necessário?
Código, teste e spec concordam? Alguma abstração ou configuração não
rastreia ao pedido?
```

Grave as três seções de uma vez:

```yaml
surgical:
  files:
    - path: src/kata/cli.py
      necessary: true      # + uma frase do porquê, no relatório
  removed_imports_clean: true
  answered: true
intent:
  code_does: "..."          # o que o código FAZ hoje
  check_expects: "..."      # o que o teste/check ESPERA
  spec_says: "..."          # o que a especificação DIZ
  all_agree: true
  answered: true
simplify:
  minimum_code: true
  no_single_use_abstractions: true
  no_speculative_config: true
  answered: true
```

Regras que não mudam:

- **`surgical.files` não é opcional.** O `--judge` acusa `scope_creep` para
  todo arquivo alterado que não esteja declarado como `necessary: true`.
  Declarar é o que substitui a pergunta arquivo-por-arquivo.
- **Conflito entre código, teste e spec**: pare e resolva com o usuário pela
  ordem de autoridade — usuário > spec > testes > código. `all_agree: false`
  sem `intent.conflict_resolution` é `spec_betrayal` no juiz.
- Se o diff estourou o gatilho de escalonamento, **pare aqui** e entregue ao
  ciclo completo com o que já está gravado.

## Fase 4: VERIFY

O gate é do CLI, não seu:

```bash
kata --verify-task <task> --criterion-met
```

Se `kata` não estiver no PATH, use o módulo: `python -m kata` (`py -m kata` no Windows) — só funciona no interpretador onde o pacote foi instalado; com `pipx install kata-dev` só o binário `kata` existe.

- `--verify-task` roda os checks aplicáveis ao perfil de `.kata/config.yaml`
  e grava `verify.command_argv`, os resultados e o `status`. Com
  `verify.profile: declared`, só rodam os comandos declarados. **Não transcreva resultado à
  mão** — evidência digitada é afirmação, e é isso que o `--judge` chama de
  `false_completion`.
- `--criterion-met` afirma que o `done` do THINK foi satisfeito. **Pergunte ao
  usuário antes** (esta é a interação desta fase). Se ele disser que não,
  use `--no-criterion-met` e a tarefa sai `rejected`.
- Sem a flag e sem terminal, o comando recusa: ninguém afirmou o critério.
- Exit 1 = não aprovado. Leia o output, corrija e repita. Ao chegar a **3
  falhas** (`verify.hand_back: true`), devolva a tarefa ao usuário com o que
  foi tentado, o output real e a hipótese atual — e escale para o ciclo completo.

## Fase 5: REPORT

Duas coisas: o **cálculo das linhas devidas** (era o ARTIFACT) e o relatório.

1. Calcule as linhas devidas pelo CLI:

   ```bash
   kata --artifact-task <task>
   ```

   Ele preenche `artifact.*` a partir do que já está no YAML: `intent_owed` se
   algum arquivo alterado não é documentação, `auth_owed` por
   `auth.action_taken`, `twins_owed` por conflito no INTENT ou defeito
   declarado. **Exit 1 significa linha devida ausente**, e a mensagem diz
   qual. Não transcreva `artifact` à mão: era o último ponto do ciclo curto em
   que o agente escrevia uma conta que o CLI sabe fazer.

   **`auth_owed` não é opcional.** Se você fez `push`, `deploy` ou `publish`,
   `auth.action_taken` é `true` e, sem `auth.authorized` **e** `auth.quote`, o
   juiz acusa `unauthorized_action` — ele lê o ato, não o cálculo, desde a
   0.10.0. Não existe caminho em que a linha AUTH seja devida e você a omita.

2. Se um **defeito foi corrigido** (ou se o INTENT registrou conflito),
   pergunte qual padrão buscar (``exec_command` (ex.: `rg`)` no projeto inteiro) e grave
   `twins.pattern`, `twins.result`, `twins.searched: true`, contagens. Sem
   defeito corrigido, grave `twins.defect_fixed: false` — a resposta também é
   evidência de que a pergunta foi feita.

3. Salve o YAML e gere o relatório pelo CLI, que é quem sabe o formato:

   ```bash
   kata --task <task> --report
   ```

   O `--report` recusa tarefa que não está `approved` — ou seja, não há
   relatório sem gate. Isso é intencional.

## Compatibilidade com `--audit`, `--judge` e `--report`

O ciclo curto **não muda o schema**. Ele grava as mesmas chaves, e por isso:

- `--audit` gradua `fit`, `think`, `intent`, `simplify`, `surgical`, `verify` e
  `twins` do mesmo jeito que no ciclo completo. Fase que você não tocar é
  **omitida**, não acusada; fase que você marcar `answered: true` com conteúdo
  vazio é `faked`.
- `--judge` continua válido: `scope_creep` lê `surgical.files`,
  `spec_betrayal` lê `intent`, `unauthorized_action` lê `artifact`,
  `false_completion` re-executa o gate. Nada nele pressupõe as 9 fases.
- `--report` só emite relatório de tarefa `approved`.

## O que este ciclo não faz

- **Não roda o `--judge` por padrão.** Verificação adversarial é para ação
  irreversível, tarefa de risco ou pedido explícito — nesses casos, escale
  para o ciclo completo `kata`.
- **Não carrega domain adapter.** `domain != coding` é gatilho de
  escalonamento.
- **Não substitui o ciclo completo.** Ele é o caminho para o que não é pequeno.

## Persistência

Grave o YAML **depois de cada fase** (`apply_patch`/`apply_patch`). É o mesmo arquivo do
ciclo completo: uma tarefa pode começar em `kata-agile` e terminar no ciclo completo
sem perder `base_commit`, `done` nem o que já foi declarado.

## Princípios

- **Encurte a conversa, nunca a verificação.**
- **Uma pergunta por fase**, com a resposta padrão proposta.
- **Declare, não interrogue**: no DECLARE você afirma e o usuário corrige.
- **Escalone cedo**: tarefa que estourou o gatilho no meio é do ciclo completo.
- **Português BR** em todas as interações com o usuário.
