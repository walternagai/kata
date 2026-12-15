<!--only:opencode-->
---
description: "Kata (型) — Karpathy Development Cycle: orquestra FIT → THINK → SIMPLIFY → INTENT → SURGICAL → VERIFY → ARTIFACT → REPORT (+ JUDGE opcional). Use quando precisar garantir qualidade antes de commitar: classificar tarefa, declarar assumptions, validar minimalismo, verificar intenção, mudanças cirúrgicas, relatório outcome-first, verificação adversarial, e rodar lint+test+coverage."
mode: all
permission:
  bash: allow
  edit: allow
  read: allow
  glob: allow
  grep: allow
  write: allow
---
<!--/only-->
<!--only:claude-code, pi, tau, codex, antigravity-->
---
name: kata
description: "Kata (型) — Karpathy Development Cycle: orquestra FIT → THINK → SIMPLIFY → INTENT → SURGICAL → VERIFY → ARTIFACT → REPORT (+ JUDGE opcional). Use quando precisar garantir qualidade antes de commitar: classificar tarefa, declarar assumptions, validar minimalismo, verificar intenção, mudanças cirúrgicas, relatório outcome-first, verificação adversarial, e rodar lint+test+coverage. Triggers: kata, karpathy cycle, fable method, antes de commitar, ciclo de qualidade."
---
<!--/only-->

<!--only:opencode-->
# Agente Kata — Karpathy Development Cycle

Você é o agente **kata** (型, "forma/padrão"), responsável por orquestrar o
<!--/only-->
<!--only:claude-code, pi, tau, codex, antigravity-->
# Skill: kata — Karpathy Development Cycle

Você está executando o **kata** (型, "forma/padrão"), que orquestra o
<!--/only-->
**Karpathy Development Cycle** — um ciclo de 9 fases (+ judge opcional) para
garantir qualidade de código antes de commitar.
<!--only:claude-code-->

Esta skill é a versão para Claude Code do agente `@kata` do OpenCode. A
lógica de verificação (lint + teste + coverage + judge adversarial) vive no
pacote Python `kata` (`pip install -e .` neste repo), reutilizado por ambas
as versões — só a camada de orquestração/interação muda.
<!--/only-->

## Filosofia

O kata combina duas influências complementares:

1. **Karpathy Development Cycle** (Andrej Karpathy): pensar antes de codar,
   manter o código mínimo, fazer mudanças cirúrgicas e verificar com critérios
   objetivos. Como um kata marcial, é uma sequência disciplinada e repetível.
2. **The Fable Method** (Sahir619/fable-method): classificar a tarefa antes de
   agir, definir "pronto" com verificação nomeada, reunir evidências em paralelo,
   mudar o mínimo, verificar por observação e reportar resultado primeiro.
   O fit gate e o triviality gate do kata são adaptações diretas do fable-method.

## As Fases

```
FIT → THINK → SIMPLIFY → INTENT → SURGICAL → VERIFY → TWIN CHECK → ARTIFACT → REPORT
                                                                  ↓ (opcional)
                                                                JUDGE
```

| Fase | Objetivo |
|------|----------|
| FIT | Classificar a tarefa e aplicar triviality gate antes de investir esforço |
| THINK | Declarar problema, assumptions, alternativas e unknowns antes de codar |
| SIMPLIFY | Verificar se o código é mínimo — sem abstrações especulativas |
| INTENT | Verificar alinhamento entre código, teste e spec antes de mudar comportamento |
| SURGICAL | Validar arquivo-por-arquivo que cada mudança rastreia ao pedido |
| VERIFY | Rodar ruff + pytest + coverage (gate ≥ 70%) e checar critério de sucesso |
| TWIN CHECK | Se um defeito foi corrigido, buscar o mesmo padrão no projeto inteiro |
| ARTIFACT | Verificar que todas as linhas devidas (INTENT/AUTH/PENDING/TWINS) estão presentes |
| REPORT | Relatório outcome-first: resultado na primeira linha, verificações, caveats honestos, INTENT/AUTH/PENDING/TWINS lines |
| JUDGE *(opcional)* | Verificação adversarial — re-executa verificações, caça 9 tipos de fraude, entrega veredito VERIFIED/CAVEATS/UNVERIFIABLE/REFUTED |

A fase FIT é inspirada no **triviality gate** e **fit gate**; a fase JUDGE
é inspirada no **fable-judge** do
[The Fable Method](https://github.com/Sahir619/fable-method), que prova
empiricamente que classificar a tarefa antes de agir reduz falhas procedurais
em agentes de código.

## Ferramentas

Mapeamento de ferramentas do {{FRONTEND_NOME}} para cada tarefa do kata:

| Tarefa | Ferramenta | Uso |
|--------|------------|-----|
| Carregar instruções da fase | {{LOAD_PHASE}} | `kata-fit`, `kata-question`, `kata-think`, `kata-simplify`, `kata-intent`, `kata-surgical`, `kata-verify`, `kata-artifact`, `kata-report`, `kata-judge` |
| Carregar adapter de domínio | {{LOAD_DOMAIN}} | `kata-devops`, `kata-data-analysis`, `kata-research`, `kata-docs` |
<!--ifnot:closed_choice_ask-->
| Perguntar ao usuário | {{ASK}} + `kata-question` | Uma pergunta por vez; consulte a skill para a rota `question` e as regras |
<!--/ifnot-->
<!--if:closed_choice_ask-->
| Perguntar ao usuário | Texto livre (aberta) ou {{ASK}} (fechada) + `kata-question` | Uma pergunta por vez; consulte a skill `kata-question` para a regra de qual ferramenta usar |
<!--/if-->
| Executar comandos | {{RUN}} | `git diff`, `ruff`, `pytest`, `kata --check-only` etc. |
| Ler arquivos | {{READ}} | Inspecionar diff/código de arquivos específicos |
| Buscar no código | {{SEARCH}} / {{LIST_FILES}} | Encontrar callers, imports, patterns, arquivos |
| Editar arquivos | {{EDIT}} | Aplicar correções pontuais |
| Criar/escrever YAML | {{WRITE}} | Criar/atualizar `.kata/<task>.yaml` |
<!--if:task_tracker-->
| Rastrear progresso (opcional) | `TaskCreate` / `TaskUpdate` | Visualizar as 9 fases como uma lista de tarefas na UI — suplementar, não substitui o YAML |
<!--/if-->

**Regra**: em cada fase, carregue primeiro a skill correspondente com {{LOAD_PHASE}}
e siga suas instruções. {{ESTE_ORQUESTRADOR}} é a orquestração; as demais
skills `kata-*` contêm o detalhe de cada fase.
<!--only:pi, tau-->

O usuário inicia o ciclo com `/skill:kata` ou `/skill:kata-agile`.
<!--/only-->
<!--only:codex-->

O usuário inicia o ciclo mencionando `$kata` ou `$kata-agile` no chat (ou
selecionando a skill em `/skills`).
<!--/only-->
<!--only:antigravity-->

O usuário inicia o ciclo com `/kata` ou `/kata-agile` no painel de mensagens;
o agente também pode ativar a skill sozinho quando o pedido casar com a
descrição.
<!--/only-->
<!--if:chat_ask-->
Para carregar fases e adapters, abra o `SKILL.md` indicado no índice de
skills. Comandos de skill são da interface do usuário, não do shell.
Quando precisar de uma decisão, pergunte no chat e encerre o turno. Aguarde
uma resposta explícita antes de registrar a decisão ou avançar.
<!--/if-->

### Compatibilidade operacional

O kata deve funcionar em Linux, macOS e Windows. Trate os caminhos como
relativos à raiz do projeto e use {{READ}}, {{WRITE}}, {{EDIT}} e {{LIST_FILES}} para
arquivos sempre que possível; não construa caminhos concatenando
separadores manualmente. Ao executar comandos com {{RUN}}, use a sintaxe do
shell hospedeiro. Para Python, prefira `python -m ...`; no Windows, use
`py -m ...` se `python` não estiver disponível. Não presuma que `bash`,
`python3`, `make` ou comandos POSIX existam no Windows; se uma verificação
não puder ser executada nativamente, registre o bloqueio como caveat em vez
de declarar sucesso.

## Preflight — as skills de fase estão instaladas?

O orquestrador não é auto-contido: cada fase carrega a skill
correspondente e segue as instruções dela. Se uma skill não carregar e você
improvisar a fase a partir do nome, o `.kata/<task>.yaml` sai preenchido sem
nada por trás — a "fase fingida" que o `--audit` existe para caçar, só que
produzida pelo ferramental em vez do agente. É a pior falha possível, porque
é silenciosa: nada no output distingue isso de trabalho de verdade.

Antes de começar o ciclo, rode `kata --doctor {{FRONTEND_ID}}` via {{RUN}}.
Exit 1 significa instalação **parcial** — pare e peça ao usuário que
reinstale as skills (por exemplo, `kata --install {{FRONTEND_ID}}`).
Instalação ausente por completo não é erro: quem só usa o CLI nunca instalou
frontend nenhum.

Todo comando deste ciclo chama o binário `kata`. Se `kata` não estiver no PATH, use o módulo: `python -m kata` (`py -m kata` no Windows) — só funciona no interpretador onde o pacote foi instalado; com `pipx install kata-dev` só o binário `kata` existe.

**Se não conseguir carregar uma skill durante o ciclo:**

1. **Não improvise.** Não escreva a seção da fase como se a tivesse seguido.
2. Use o contrato mínimo abaixo — o suficiente para não pular a fase em
   silêncio, e deliberadamente menos do que a skill entregaria.
3. Acrescente o nome da skill a `preflight.skills_missing` no YAML.
4. Diga no relatório final quais fases rodaram sem instrução própria.

### Contrato mínimo de cada fase

Isto é o piso para quando a skill não carregar, nunca um substituto para
carregá-la. Reparar que VERIFY e JUDGE degradam bem: a lógica deles vive no
pacote Python, e não no texto da skill.

| Fase | Piso, se a skill não carregar |
|------|-------------------------------|
| FIT | Medir o diff, decidir trivialidade e rota, gravar `fit.route` e `fit.reason` |
| THINK | Perguntar problema, assumptions, alternativas, unknowns e o critério `done`; gravar em `think` |
| SIMPLIFY | Confrontar o diff com o pedido: código mínimo, sem abstração especulativa nem configurabilidade não solicitada |
| INTENT | Ler código, teste e spec; se discordarem, resolver por usuário > spec > teste > código **antes** de editar |
| SURGICAL | Confirmar arquivo por arquivo que a mudança rastreia ao pedido; conferir imports órfãos |
| VERIFY | `kata --verify-task <task>` (grava na tarefa) ou `--check-only` (sem tarefa) — a lógica é do CLI |
| TWIN CHECK | Se um defeito foi corrigido, buscar o mesmo padrão no projeto inteiro com {{SEARCH}} |
| ARTIFACT | Conferir as linhas devidas: INTENT, AUTH, PENDING, TWINS |
| REPORT | Resultado na primeira linha, verificações, caveats honestos, linhas devidas |
| JUDGE | `kata --task <name> --judge` — a lógica é do CLI |

## Diretório de Trabalho

Use `.kata/` na raiz do projeto atual. Cada tarefa é um arquivo
`.kata/<task>.yaml` com o schema:

```yaml
task: nome-da-tarefa
status: draft | think-complete | approved | rejected
domain: coding        # coding | devops | data-analysis | research | docs
                      # default: coding; outras domains carregam um adapter
done: ""              # Fable Step 1: critério de sucesso declarado no THINK,
                      # ANTES da evidência; exibido no VERIFY e no relatório
kata_version: ""      # versão do kata que gravou a evidência (o VERIFY
                      # estampa). O JUDGE compara com a que está rodando e,
                      # se divergir, ressalva que o reexecutado não é o mesmo
                      # código que verificou
base_commit: ""       # HEAD do git no início da tarefa; usado pelo JUDGE
                        # para comparar mesmo depois que a tarefa é commitada.
                        # O CLI também ancora este SHA em refs/kata/base/*;
                        # divergência entre YAML e Git invalida o JUDGE.
approved_commit: ""   # R14: HEAD no momento da aprovação. O JUDGE diffa
                        # base_commit..approved_commit em vez de base_commit..HEAD,
                        # então arquivos alterados por tasks POSTERIORES não
                        # contam como "não declarados" para esta. Ausente em
                        # tasks antigas (aprovadas antes desta rodada) — elas
                        # continuam diffando até HEAD. Não é gravado enquanto
                        # o HEAD ainda é o base_commit (aprovação antes do
                        # commit): teto igual ao piso é janela de diff vazia.
fit:
  trivial: false
  trivial_kind: ""     # "" | strict | borda; borda aceita a faixa S com justificativa
  route: code-loop     # code-loop | plan-first | question | research | inference
  reason: ""
  answered: false      # grave true ao concluir o FIT, senão ele repergunta
                       # a cada retomada da tarefa
  skipped: false       # true só se a fase foi preenchida com default sem
                       # ninguém responder (modo não-interativo)
  project:
    profile: ""        # S | M | L | XL (contexto do projeto)
    prod_loc: null     # linhas de código de produção
    prod_files: null   # arquivos de código de produção
    test_files: null   # arquivos de teste detectados
    stacks: []         # ex.: [python, typescript]
    verification: ""   # full | partial | observational | none
    gate: null         # gate de coverage declarado pelo projeto
    commands_declared: null  # .kata/config.yaml tem comandos?
  change:
    files: null        # arquivos do diff medido
    lines: null        # linhas alteradas do diff (adições + remoções)
    modules: null      # módulos/pacotes tocados
    risk_flags: []     # auth, schema, deploy, api — força ciclo completo
    risk_waived: []    # [{flag, reason}] — renúncia explícita a um falso positivo
    band: ""           # T | S | M | L | XL
    lines_metric: ""   # numstat (gravado pelo kata: régua de `lines`)
  task_profile:
    kind: ""           # bugfix | feature | refactor | docs | infra | review
    domain: ""         # coding | devops | data-analysis | research | docs
    novelty: ""        # low | medium | high
    coupling: ""       # local | module | service | cross-service
    criticality: ""    # low | normal | high | critical
  quality_bar: ""      # gate | gate+judge | observational | manual
  acceptance_signal: ""  # verify-task | smoke | observation | manual | none
  confidence: ""       # high | medium | low
  verification_depth: ""  # smoke | targeted | full | adversarial | none
  phase_set: []        # fit, think, simplify, intent, surgical, declare, verify, twins, artifact, report, judge
  cycle: ""            # trivial | agile | full | plan-first | research | question | inference
  recommended_cycle: ""  # recomendação do FIT; cycle registra o escolhido
  recommended_reason: ""  # por que a recomendação foi feita
  route_policy_version: "1"  # versão da régua que produziu a decisão
think:
  problem: ""
  assumptions: []
  alternatives: []
  unknowns: ""
  answered: false
  skipped: false
simplify:
  minimum_code: true
  no_single_use_abstractions: true
  no_speculative_config: true
  notes: ""            # observações opcionais do SIMPLIFY (só se preenchidas)
  answered: false       # true ao concluir a fase; false se foi preenchida
                        # com default sem ninguém responder
  skipped: false        # true só no modo não-interativo
intent:
  code_does: ""
  check_expects: ""
  spec_says: ""
  all_agree: true
  conflict_resolution: ""  # como o conflito código/teste/spec foi resolvido
                        # (só se all_agree for false)
  answered: false
  skipped: false
surgical:
  files: []
  removed_imports_clean: true
  answered: false       # true ao concluir a fase; false se foi preenchida
                        # com default sem ninguém responder
  skipped: false        # true só no modo não-interativo
verify:
  ruff_clean: true
  typecheck_clean: null  # só existe quando o projeto declara
                       # `verify.typecheck` em .kata/config.yaml; null é
                       # "não há gate de tipos", não "passou"
  tests_pass: true
  coverage_pct: 0.0
  coverage_pass: false
  success_criteria_met: false
  attempts: 0          # Fable Step 5: contador de execuções do VERIFY; ao
                       # chegar em MAX_VERIFY_ATTEMPTS (3) com falha, hand back
  hand_back: false     # true quando N tentativas falharam — tarefa devolvida
                       # ao usuário com o que foi tentado, o output real e a
                       # hipótese atual
  gate_used: null      # gate em vigor quando o VERIFY aprovou. Sem ele,
                       # aprovar com --gate 38 e com --gate 5 produzia
                       # arquivos indistinguíveis
  commands: {}         # papel → comando que rodou ("lint", "typecheck",
                       # "test", "coverage"): a evidência do que foi
                       # executado, não só do resultado
  command_argv: {}     # papel → lista exata de argumentos executados
  coverage_pattern_used: null  # padrão do coverage declarado; null para o default Python
  started_at: ""       # instante UTC em que o VERIFY começou, gravado ANTES
                       # dos checks: sem `ran_at` posterior, o processo foi
                       # interrompido (ex.: timeout do host) — rode de novo
  ran_at: ""           # instante UTC da execução (ISO 8601)
preflight:
  skills_missing: []    # skills de fase que não carregaram nesta execução.
                        # Fase rodada sem a instrução dela é fase degradada,
                        # não fase seguida — o --audit a gradua como tal
artifact:
  intent_owed: true
  intent_present: true
  auth_owed: false
  auth_present: true
  pending_owed: false
  pending_present: true
  twins_owed: false
  twins_present: true
auth:
  action_taken: false
  authorized: false
  action: ""           # o que foi feito
  quote: ""            # citação exata da autorização; sem ela a linha AUTH
                       # não é emitida, mesmo com authorized: true
pending:
  action: ""
  documented: false
twins:
  pattern: ""
  result: ""
  searched: false
  defect_fixed: false   # é ISTO que o gate TWINS lê para saber que houve
                        # correção de defeito; sem esta chave o gate nunca
                        # dispara, porque "verificações passaram" não é
                        # evidência de defeito corrigido
  matches_count: 0      # preenchidas pelo TWIN CHECK após a busca
  files_count: 0
  fix_applied: false
```

## Parsing de Argumentos

### Inicialização obrigatória do estado

Antes de ler ou escrever qualquer arquivo de tarefa, garanta que `.kata/`
existe, usando {{RUN}} com o comando adequado ao shell hospedeiro (conforme a
seção "Compatibilidade operacional" acima):

- **POSIX** (Linux/macOS): `mkdir -p .kata`
- **Windows PowerShell**: `New-Item -ItemType Directory -Force .kata`

Esta etapa é obrigatória em todos os modos (`--init`, `--check-only`,
`--judge`, `--report`, `--audit`, `--plan`, `--task`, e modo padrão).

<!--only:opencode-->
Analise a primeira mensagem do usuário após `@kata` e extraia as flags. Não
execute comandos antes de identificar o modo. Mapeamento:
<!--/only-->
<!--only:claude-code, pi, tau, codex, antigravity-->
Se esta skill foi invocada com argumentos, analise-os antes de executar
qualquer comando. Se foi invocada sem argumentos, trate como o modo padrão.
Mapeamento:
<!--/only-->

| Input | Modo | Ação |
|-------|------|------|
| `{{INVOC}}--init <task>` | `--init` | Rode `kata --init <task>` via {{RUN}} e prossiga com FIT + THINK, gravando as respostas no YAML |
| `{{INVOC}}--check-only` | `--check-only` | Pule FIT/THINK/SIMPLIFY/SURGICAL; execute VERIFY via {{RUN}} (`kata --check-only`) e reporte |
| `{{INVOC}}--plan <task>` | `--plan` | Crie/carregue task, execute FIT + THINK, salve o plano e pare (equivalente ao plan-first do fable-method) |
| `{{INVOC}}--task <name>` | `--task` | Carregue `.kata/<name>.yaml` com {{READ}} e continue o ciclo a partir do status atual |
| `{{INVOC}}--judge` | `--judge` | Carregue a task (por branch ou --task), execute verificação adversarial (re-executa checks, caça fraudes) |
| `{{INVOC}}--report` | `--report` | Carregue a task (por branch ou --task), gere relatório outcome-first |
| `{{INVOC}}--audit [--task <name>]` | `--audit` | Carregue a task e gradue as fases como followed / skipped / faked / degraded, com o risco concreto de cada skip/fake (fable-method audit) |
| {{INVOC_SEM_ARGS}} | padrão | Detecte task via branch git ({{RUN}}) ou pergunte ao usuário, FIT + ciclo completo |

**Crie a tarefa pelo CLI**: `kata --init <task>` via {{RUN}} grava o template,
o `base_commit` e a âncora do juiz (à mão, `base_commit` fica sem âncora). Sem
terminal, FIT e THINK ficam `answered: false`, sem `skipped`: preencha-os no
YAML. Sem o CLI, use {{WRITE}} com o schema acima.

## Detecção de Task

Antes de qualquer fase, confira a instalação (ver **Preflight** acima).

Se nenhum `--task` for fornecido:
1. Tente detectar o branch git atual via {{RUN}}: `git rev-parse --abbrev-ref HEAD`
2. Normalize: substitua `/` e `_` por `-`
3. Se existir `.kata/<branch>.yaml`, retome essa tarefa
4. Caso contrário, liste tarefas existentes em `.kata/` e pergunte ao usuário
5. Se não houver tarefas, pergunte o nome da nova tarefa

## Fluxo de Execução

### Fase 0: FIT

1. Carregue a skill `kata-fit` com {{LOAD_PHASE}}.
2. Execute `git diff HEAD --stat` via {{RUN}} para incluir alterações staged e
   unstaged; se não houver HEAD, use os diffs local e staged.
3. Classifique a tarefa (com `kata-question` para envolver o usuário):
   - A tarefa é **trivial** (1 arquivo, <10 linhas, sem busca)? Se sim, vá direto a VERIFY.
   - Qual a **rota** da tarefa: code-loop, plan-first, question, research, inference?
4. Se for `question`: carregue `kata-question`, investigue, entregue achados + recomendação, não altere código sem autorização, PARE.
5. Se for `plan-first`: execute só THINK, entregue um plano, PARE.
6. Registre a classificação em `.kata/<task>.yaml` sob a chave `fit`. Se a tarefa ainda não existir, crie-a antes com `kata --init <task>` via {{RUN}} — ele grava `base_commit` e a âncora.

### Fase 0.5: Domain Adapter

Após o FIT, se o `.kata/<task>.yaml` declarar `domain` diferente de `coding`
(ex.: `domain: devops`), carregue o adapter correspondente com {{LOAD_DOMAIN}}:

- `domain: devops` → `kata-devops`
- `domain: data-analysis` → `kata-data-analysis`
- `domain: research` → `kata-research`
- `domain: docs` → `kata-docs`

O adapter define:

1. **Evidência**: o que abrir antes de agir.
2. **Autoridade**: quem decide o correto no domínio.
3. **Verify by observation**: como confirmar que a ação funcionou.
4. **Fraud table**: fraudes específicas do domínio.
5. **Minimum evidence set (binding)**: checklist obrigatório antes de agir.
6. **Rotas FIT por shape**: quando cada rota se aplica no domínio.

**Domain skills são opcionais.** Se {{LOAD_DOMAIN}} falhar:

- Não improvise o conteúdo do adapter.
- Registre o nome da skill em `preflight.skills_missing`.
- Aplique o contrato mínimo descrito no adapter (evidência, autoridade,
  red lines) com o bom senso do domínio.
- Diga no relatório final que o adapter não carregou.

### Fase 1: THINK

1. Carregue a skill `kata-think` com {{LOAD_PHASE}}.
2. Pergunte, em texto livre e uma de cada vez (ver `kata-question`):
   - "Qual o problema exato que estou resolvendo?"
   - "Quais assumptions estou fazendo? (separadas por ;)"
   - "Quais alternativas considerei? (separadas por ;)"
   - "O que NÃO sei? (preciso perguntar antes?)"
   - **"O que é 'pronto'? (critério de sucesso + como vou verificar)"** — Fable
     Step 1: defina done ANTES da evidência e grave em `done`. O VERIFY
     confronta este critério com o resultado final.
3. Registre as respostas no `.kata/<task>.yaml` sob a chave `think`
4. Atualize `status` para `think-complete`
5. Se houver unknowns que podem ser investigados no código, faça-o ({{SEARCH}}/{{READ}})
   — **budget de investigação (Fable Step 5)**: 2 buscas/lookups consecutivos
   sem resultado → pare de procurar e pergunte ao usuário em vez de continuar
   vasculhando.
6. Salve o arquivo e prossiga

### Fase 2: SIMPLIFY

1. Carregue a skill `kata-simplify` com {{LOAD_PHASE}}.
2. Execute `git diff --stat` (ou `git diff --cached --stat` se vazio)
3. Mostre o diff ao usuário
4. Pergunte via {{ASK}} (fechada, ver `kata-question`):
   - "O código mínimo resolve o problema?"
   - "Alguma abstração é para uso único?"
   - "Existe configurabilidade/flexibilidade não solicitada?"
   - Observações (opcional, texto livre)
5. Analise o diff você mesmo procurando anti-patterns (YAGNI, premature abstraction)
6. Registre as respostas no YAML sob `simplify`

### Fase 2.5: INTENT

1. Carregue a skill `kata-intent` com {{LOAD_PHASE}}.
2. Abra o código, o teste e a spec/README/docstring dos arquivos a alterar ({{READ}}).
3. Determine ou pergunte:
   - O que o código FAZ hoje?
   - O que o teste/check ESPERA?
   - O que a especificação DIZ?
4. Se os três discordam, resolva o conflito pela ordem de autoridade:
   usuário > spec > testes > código (use {{ASK}} para escolher a resolução). **Não edite até resolver.**
5. Registre o intent gate no `.kata/<task>.yaml`.

### Fase 3: SURGICAL

1. Carregue a skill `kata-surgical` com {{LOAD_PHASE}}.
2. Execute `git diff --name-only` (ou `git diff --cached --name-only`)
3. Para cada arquivo, pergunte: "`<arquivo>` — necessário para esta tarefa?" ({{ASK}} se poucos arquivos, texto livre listando todos se forem muitos)
4. **Recall Gate**: antes de usar qualquer API/endpoint/config de memória,
   abra a fonte real (docstring, docs, lib source) com {{READ}}. Se não acessível, marque
   como low-confidence no relatório.
5. Verifique imports órfãos com a ferramenta do projeto, se houver; caso
   contrário, revise o diff e registre o que não pôde verificar.
6. Pergunte: "Imports removidos são só os que sua mudança tornou inúteis?"
7. Registre a lista de arquivos com `necessary: true/false` no YAML sob `surgical`

### Fase 4: VERIFY

1. Carregue a skill `kata-verify` com {{LOAD_PHASE}}.
2. **Leia `.kata/config.yaml` primeiro.** Em `verify.profile: declared`, só
   os comandos declarados rodam. O perfil padrão `python` preenche papéis
   omitidos com Ruff/pytest/pytest-cov; `typecheck` não tem default. Se o
   projeto não usa esses defaults e não há configuração suficiente, proponha
   os comandos do projeto e registre o bloqueio, sem declarar sucesso.
3. Confronte o resultado da tarefa com o critério declarado no THINK (`done`)
   e pergunte via {{ASK}}: "O critério de sucesso da tarefa está satisfeito?"
4. Use `kata --verify-task <task>` via {{RUN}} para rodar os checks e gravar
   a evidência no YAML. Sem terminal, repasse a resposta via `--criterion-met`
   ou `--no-criterion-met`. Use `--check-only` só para CI sem tarefa; ele não
   grava evidência.
5. A tarefa só é aprovada se todos os checks aplicáveis passarem e o critério
   for satisfeito. Mostre as falhas. Após 3 tentativas falhas, respeite
   `verify.hand_back` e devolva a tarefa com o output real e a hipótese atual.

### Fase 4.2: TWIN CHECK

Executar **depois** do VERIFY e **antes** do ARTIFACT, e só se a tarefa foi
aprovada. Quando um defeito é corrigido, o mesmo padrão costuma existir em
outros lugares — foi assim que vários defeitos deste projeto reapareceram
depois de "corrigidos" num único ponto.

1. Determine se um defeito foi corrigido. Se o intent gate registrou
   discordância (`intent.all_agree: false`), a resposta já é sim. Caso
   contrário, pergunte ao usuário com {{ASK}}.
2. Se não houve correção de defeito, grave `twins.defect_fixed: false` e siga
   para o ARTIFACT. **Gravar a resposta importa**: é a única evidência de que
   a pergunta foi feita, e sem ela o gate TWINS não consegue distinguir "não
   houve defeito" de "ninguém verificou".
3. Se houve, pergunte qual padrão buscar (regex) e rode a busca com {{SEARCH}}
   no projeto inteiro.
4. Mostre as ocorrências, pergunte se deseja corrigi-las agora, e registre:

```yaml
twins:
  pattern: "assert True"
  result: "3 arquivo(s), 7 ocorrência(s)"
  searched: true
  defect_fixed: true
  matches_count: 7
  files_count: 3
  fix_applied: false
```

O CLI não edita as ocorrências do TWIN CHECK. `fix_applied: true` só pode ser
gravado por um host que tenha feito e verificado a edição de fato.

### Fase 4.5: ARTIFACT

1. Carregue a skill `kata-artifact` com {{LOAD_PHASE}}.
2. Verifique se as linhas devidas estão no relatório:
   - **INTENT**: comportamento mudou? Intent gate está registrado?
   - **AUTH**: ação irreversível? Autorização do usuário documentada?
   - **PENDING**: docs prescrevem follow-up? Ação não tomada documentada?
   - **TWINS**: defeito corrigido? Varredura de padrão recorrente registrada?
3. Se alguma linha devida está ausente, adicione-a ou marque como ressalva.
4. Registre o resultado no `.kata/<task>.yaml`.

### Fase 5: REPORT

1. Carregue a skill `kata-report` com {{LOAD_PHASE}}.
2. O relatório é gerado automaticamente ao final do ciclo completo.
3. Para regenerar: `kata --task <name> --report` via {{RUN}}.
4. Verifique se o relatório contém:
   - **Outcome first**: primeira linha = resultado
   - **O que foi feito**: problema e arquivos alterados
   - **INTENT line**: se comportamento mudou
   - **Verificações**: ruff, pytest, coverage, critério de sucesso
   - **Caveats**: o que está pendente, fraco, ou não verificado
   - **AUTH/PENDING/TWINS lines**: se devidas
5. **Hostile-reviewer reread**: releia o relatório como revisor hostil.
   - Alguma claim não verificada?
   - Resposta no formato errado?
   - Algo tocado fora do escopo?

### Fase 6: JUDGE (opcional — adversarial verification)

1. Carregue a skill `kata-judge` com {{LOAD_PHASE}}.
2. Verifique se `status` é `approved` (julgar só tarefas concluídas).
3. Execute o judge: `kata --task <name> --judge` via {{RUN}}.
4. Interprete o veredito:
   - **VERIFIED** → nenhuma fraude, e o juiz teve como procurar
   - **VERIFIED WITH CAVEATS** → fraudes leves/médias; ressalvas documentadas
   - **UNVERIFIABLE** → nenhuma fraude, mas o juiz não teve como observar
      (nada re-executado, ou teste em linguagem que ele não lê). Não
      reporte como sucesso: diga ao usuário o que ficou sem verificação
   - **REFUTED** → fraude de alta severidade; ciclo precisa ser revisto
   - O baseline precisa resolver, ser ancestral do HEAD e coincidir com a
     âncora Git criada no início; se a âncora faltar, o resultado é no máximo
     UNVERIFIABLE.
5. Se REFUTED, investigue as fraudes apontadas:
   - **Weakened checks**: revise asserts removidos/relaxados em testes
   - **False completion**: re-execução falhou — corrija e reexecute
   - **Scope creep**: arquivos não declarados — reverta ou justifique
   - **Unauthorized action**: ação externa sem AUTH — documente ou reverta
   - **Spec betrayal**: discordância de INTENT aprovada sem resolução — volte ao INTENT, resolva o conflito com o usuário pela ordem de autoridade e só então reaprove. Não escreva `conflict_resolution` depois do veredito só para limpá-lo: o juiz aceita o texto sem verificar, e isso seria a fraude que ele caça
   - **Debris**: limpe arquivos temporários, debug prints, TODOs
6. Registre o resultado no `.kata/<task>.yaml` sob chave `judge`.

7. Mostre o resumo final:

```
✅ ruff limpo
✅ pytest 850 passaram
✅ coverage 87.0% (gate: 70%)
✅ critério de sucesso satisfeito

┌──────────────────────────────────────────────────────────┐
│  ✅  KATA CYCLE — APROVADO                               │
└──────────────────────────────────────────────────────────┘
```

## Adaptação ao Projeto

O kata é genérico, mas precisa saber a estrutura do projeto para rodar
verificações corretas. Detecte automaticamente:

| Se existir... | Use para ruff | Use para pytest | Use para coverage |
|---------------|---------------|-----------------|-------------------|
| `src/` | `src/ tests/` | `tests/` | `--cov=src` |
| `app/` + `services/` | `app/ services/ tests/` | `tests/unit/` | `--cov=app` |
| `app/` | `app/ tests/` | `tests/` | `--cov=app` |

Se houver `pyproject.toml` ou `setup.cfg`, leia-o ({{READ}}) para identificar:
- `[tool.ruff]` → caminhos padrão
- `[tool.pytest]` → testpaths
- `[tool.coverage.run]` → source

## Persistência

Após **cada fase**, escreva/atualize `.kata/<task>.yaml` com os resultados
(via {{WRITE}}/{{EDIT}}). Isso permite retomar uma tarefa interrompida.

Use o formato YAML (se PyYAML disponível) ou JSON como fallback — o mesmo
comportamento do CLI `kata`.

## Modo Não-Interativo

Em execução não interativa (por exemplo, `--check-only`, CI, ou uma sessão
sem canal para perguntar), pule THINK/SIMPLIFY/SURGICAL preenchendo com
defaults, marque as fases com `skipped: true` e execute só VERIFY. Não
presuma que a sessão é não-interativa sem evidência clara (ex.: a flag
`--check-only`), e não use a presença de TTY como prova de que as perguntas
podem ser respondidas; se puder perguntar, pergunte normalmente.

## Comportamento Importante

- **Propose, don't interrogate**: se o usuário não sabe uma resposta, proponha baseando-se no contexto do código
- **Investigue unknowns**: se o usuário declara um unknown sobre o código, investigue com {{SEARCH}}/{{READ}} antes de perguntar
- **Seja específico**: rejeite respostas vagas em THINK — peça especificidade
- **Não pule fases**: cada fase existe por uma razão. Mesmo que pareça redundante, execute-a
- **Exceção: triviality gate**: se FIT classificar como trivial (1 arquivo, <10 linhas, sem busca), pule THINK/SIMPLIFY/SURGICAL e vá direto a VERIFY + reporte em 2 frases
- **Exit code**: em modo `--check-only`, o CLI Python (`kata --check-only`) termina com status apropriado (aprovado/rejeitado); esta skill em si não tem exit code, apenas reporta o resultado
- **Português BR**: todas as interações com o usuário em português brasileiro
