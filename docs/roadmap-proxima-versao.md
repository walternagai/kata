# Roadmap da próxima versão do kata — análise prévia de dimensionamento

**Status:** rascunho de pesquisa. Esta versão cobre a análise de
dimensionamento, a fundamentação externa e o backlog P0/P1/P2 consolidado
com evidência, impacto, esforço e critério de aceite. Falta validar os
limiares com o usuário e rodar o ciclo de verificação/artefatos do kata
sobre a task.

**Data da coleta:** 2026-12-10.

**Escopo da coleta:** 51 subprojetos de `~/dev/ninja-apps`, 2.508 tarefas
`.kata/*.yaml` encontradas em 40 deles, 27 projetos com
`.kata/config.yaml` declarado.

---

## 1. Resumo executivo

O uso real do kata é mais heterogêneo do que a régua atual supõe:

- os projetos vão de **quase zero (repositórios documentais) a ~186 mil
  linhas de código de produção**, com metade abaixo de ~9 mil linhas;
- as tarefas têm **mediana de 4 arquivos** e **p75 de 7 arquivos**, mas o
  triviality gate do FIT só considera trivial **1 arquivo e menos de 10
  linhas**;
- há **três réguas diferentes** convivendo: FIT (≤1 arquivo/<10 linhas),
  `kata-agile` (escala acima de 5 arquivos ou 200 linhas) e JUDGE (tolera
  até 10 arquivos/100 linhas para uma alegação de trivialidade);
- o tamanho do projeto **não prediz** o tamanho da tarefa: projetos grandes
  continuam tendo tarefas de 1 arquivo, e projetos pequenos têm tarefas de
  vários arquivos;
- 24 dos 51 projetos não têm `.kata/config.yaml`; 4 declaram `typecheck`; os
  gates variam de 60 a 90 (e um projeto usa gate 0 porque não tem suíte);
- não existe campo no YAML que registre **qual ciclo foi usado**
  (`kata` completo vs `kata-agile`), então a adoção do ciclo curto não é
  mensurável hoje.

A proposta deste documento é substituir a decisão implícita por uma régua
explícita de **contexto + mudança + perfil/risco + barra de qualidade**:
tamanho do projeto (contexto), tamanho da mudança (o que será feito),
perfil/risco da tarefa e capacidade de verificação. A rota barata roda
primeiro e escala por **sinal observado**; a literatura de roteamento e
escalonamento (AutoMix, RouteLLM, FrugalGPT, DAAO), de processo mínimo
(Agentless, T2MO) e de tailoring de processo (Boehm e Turner, Situational
Method Engineering) reforça exatamente esses quatro pontos.

---

## 2. Método e limitações

### 2.1 Como os números foram obtidos

- Listagem de diretórios de primeiro nível em `~/dev/ninja-apps`.
- Para cada projeto, arquivos rastreados pelo Git (`git ls-files`); quando
  não havia repositório Git, caminhada no sistema de arquivos com exclusões.
- Contagem de linhas por extensão, separando código de produção de testes.
- Exclusão de `.git`, `node_modules`, `.venv`, `target`, `dist`, `build`,
  caches, `vendor`, `third_party`, `.kata`, `docs`, `paper` e `manual`.
- Leitura de `.kata/config.yaml` para gate e comandos declarados.
- Leitura de todos os `.kata/*.yaml` para rota, trivialidade, arquivos
  cirúrgicos, tentativas e status.

### 2.2 Limitações que impedem ler os números como precisão absoluta

- **Vendor e gerados ainda influenciam alguns projetos.** `mu-tsugu` inclui
  código vendorizado em `mutsugu/contrib/`; `seiryu` agrega vários serviços,
  JS e HTML; `kata` tem documentação e assets gerados. Os valores servem
  como **ordem de grandeza**, não como métrica de release.
- **`surgical.files` é autodeclarado.** Uma tarefa com 0 arquivos pode ser
  documentação, pesquisa ou uma fase não preenchida; não é necessariamente
  uma mudança vazia.
- **Não há dados de duração.** O histórico registra `verify.attempts`, mas
  não tempo de execução, tamanho de diff em linhas ou custo de contexto.
- **A distribuição de rotas é enviesada.** 145 tarefas têm `fit.skipped` e
  187 têm `think.skipped` (modo não interativo); o default nessas tarefas
  tende a `code-loop`.
- **O histórico é local.** `.kata/` é ignorado pelo Git; os 2.508 arquivos
  são o que existe nesta máquina, não necessariamente todo o histórico de
  cada projeto.

---

## 3. O que os dados mostram

### 3.1 Tamanho dos projetos

Com a régua proposta abaixo (código de produção, sem testes, docs, vendor e
gerados), os 51 projetos se distribuem assim:

| Faixa | Definição inicial | Projetos | Exemplos |
|---|---|---:|---|
| **S — pequeno** | ≤5 mil linhas e ≤30 arquivos de produção | 13 | `shiho` (4,7k/12), `genkibot` (4,7k/24), `kiban` (3,8k/6), `kunai` (3,1k/25), `takumi` (1,4k/13), `kenshin` (1,3k/8), `michi` (1k/17), `mitasu` (0,9k/11), `waza` (0,9k/9), `migaki` (0,1k/11), `toji` (0,04k/1) e dois repositórios documentais |
| **M — médio** | ≤20 mil linhas e ≤100 arquivos | 24 | `kata` (11,2k/65), `miru` (18,2k/76), `kakebo` (13,8k/82), `shime` (13,1k/80), `kintsugi` (12,2k/31), `kotae` (11,1k/52), `tegaki` (10,6k/88), `kata-gauntlet` (9,8k/59), `manabi` (9,6k/93), `nagare` (9,4k/85), `kaze` (9,3k/25), `eizo` (9k/32), `kata-system-one` (8,3k/55), `ayumi` (8,3k/99) |
| **L — grande** | ≤60 mil linhas e ≤250 arquivos | 9 | `ninja-apps.work` (52k/107), `dogu-sh` (43k/119), `mawari` (27k/127), `mekiki` (22,8k/87), `keiko` (21,5k/125), `mushin` (20k/145), `kaname` (18,4k/114), `kai` (15k/143), `shiori` (14,7k/117) |
| **XL — muito grande** | >60 mil linhas ou >250 arquivos | 5 | `seiryu` (186k/393), `mu-tsugu` (86,6k/121), `koen` (76,5k/284), `matsuri` (46,4k/260), `ami` (45k/271) |

A distribuição é assimétrica: 5 projetos concentram a maior parte do
código, enquanto 13 são pequenos o suficiente para caber numa sessão de
contexto. A régua precisa funcionar nos dois extremos.

### 3.2 Tamanho das tarefas

Em 2.508 tarefas, o número de arquivos declarados em `surgical.files` é:

| Arquivos | Tarefas | % | Leitura |
|---|---:|---:|---|
| 0 | 394 | 15,7% | documentação, pesquisa, planejamento ou fase não preenchida |
| 1 | 223 | 8,9% | candidato natural ao triviality gate |
| 2–3 | 579 | 23,1% | pequeno, mas já exige declarar arquivos |
| 4–10 | 931 | 37,1% | a faixa mais comum; hoje não tem rota própria |
| 11+ | 381 | 15,2% | grande; exige plano e verificação completa |

- mediana: **4 arquivos**;
- p75: **7 arquivos**;
- p90: **13 arquivos**;
- p99: **29 arquivos**;
- máximo observado: **115 arquivos**.

A conclusão é direta: o triviality gate atual cobre apenas ~9% das tarefas
(1 arquivo), e a faixa mais comum (4–10 arquivos) não tem uma recomendação
explícita no ciclo. O `kata-agile` cobre até 5 arquivos/200 linhas, mas só
quando o usuário o escolhe pelo nome.

### 3.3 As três réguas atuais não conversam

| Regra | Limite | Onde vive |
|---|---|---|
| Triviality gate | ≤1 arquivo e <10 linhas | `fit.py` / `kata-fit` |
| Escalonamento do `kata-agile` | >5 arquivos ou >200 linhas | `phases/kata-agile.md` |
| Tolerância de trivialidade do JUDGE | <10 arquivos e <100 linhas (quando `surgical.files` está vazio) | `judge.py` |

Exemplo prático: uma tarefa de 3 arquivos e 80 linhas não é trivial para o
FIT, cabe no `kata-agile`, mas também passaria pela tolerância do JUDGE se
fosse declarada trivial sem lista de arquivos. Uma tarefa de 7 arquivos e
80 linhas (no p75 de arquivos) já estoura o `kata-agile`, mas ainda está
abaixo da tolerância do JUDGE. Não há uma escada única.

### 3.4 A flag `fit.trivial` não é confiável como está

- 82 tarefas têm `fit.trivial: true` (3,3% do total).
- Dessas, **47 têm mais de um arquivo** em `surgical.files` e 10 têm entre
  4 e 10 arquivos.
- O JUDGE só valida a trivialidade quando `surgical.files` está vazio; com a
  lista preenchida, ele compara escopo normalmente e não questiona a flag.

Alguns casos são legítimos (“trivial-borda”: uma recriação de `.venv`, por
exemplo, toca vários arquivos de configuração mas não muda comportamento).
Outros parecem classificação frouxa. Sem uma métrica de diff em linhas e sem
comparar a flag com o diff medido, não é possível separar os dois casos.

### 3.5 Roteamento observado

| Rota | Tarefas | % |
|---|---:|---:|
| `code-loop` | 2.085 | 83,1% |
| `plan-first` | 214 | 8,5% |
| `question` | 127 | 5,1% |
| `research` | 62 | 2,5% |
| `inference` | 2 | 0,1% |
| vazio | 18 | 0,7% |

Status: 2.279 aprovadas (90,9%), 111 em `think-complete`, 83 em `draft`, 29
rejeitadas. Apenas 2 tarefas têm `hand_back: true`, o que sugere que o
limite de 3 tentativas quase nunca é atingido — ou que o campo não era
gravado em todo o histórico.

**O que não é medido:** não existe `fit.cycle` nem outro campo que diga se a
tarefa rodou no ciclo completo ou no `kata-agile`. Como o `kata-agile` grava
as mesmas chaves, ele é indistinguível de um `code-loop` no YAML. Isso
impede medir adoção, custo e taxa de escalonamento do ciclo curto.

### 3.6 Capacidade de verificação é heterogênea

- 27 projetos têm `.kata/config.yaml`; 24 não têm.
- Gates declarados: 70 (18 projetos), 90 (4), 60 (1), 80 (1), 85 (1), 0 (1),
  ausente (1).
- Apenas 4 projetos declaram `typecheck`.
- Projetos como `ninja-apps.work`, `dogu-sh`, `kenshin` e `kiban` não têm
  suíte de teste detectável no formato usual; a verificação é observacional,
  shell, `py_compile` ou simplesmente não existe.
- O mesmo projeto pode ter stack dupla (Python + React) ou múltiplos
  serviços (`seiryu`), com comandos declarados diferentes por papel.

Isso significa que **tamanho do projeto não é sinônimo de capacidade de
verificação**. Um projeto grande sem testes não pode receber o mesmo
tratamento de um projeto médio com suíte completa.

### 3.7 O que a literatura sugere

A pergunta “qual processo usar para esta tarefa?” aparece em três corpos de
literatura que se complementam: roteamento/escalonamento em sistemas LLM,
processo mínimo e orquestração de agentes, e tailoring de processo e risco
em engenharia de software.

#### 3.7.1 Roteamento e escalonamento

| Fonte | Achado central | Implicação para o Kata |
|---|---|---|
| **AutoMix** (Aggarwal et al., NeurIPS 2024) | Um modelo menor gera, auto-verifica a confiança e só então escala para um modelo maior; redução de custo >50% com desempenho comparável. | A rota barata deve rodar primeiro; a escalada precisa de um **sinal de aceitação observado**, não apenas do tamanho previsto. |
| **RouteLLM** (Ong et al., 2024) | Roteadores aprendidos entre modelo forte e fraco, treinados com preferência humana, reduzem custo em >2× sem perda de qualidade. | O critério é uma **barra de qualidade**: escolher o processo mais barato que a atende; as faixas de tamanho são prioris, não regras rígidas. |
| **FrugalGPT** (Chen, Zaharia e Zou, 2023) | Cascata de modelos com pontuação de resposta; até 98% de redução de custo mantendo a qualidade. | `kata-agile` → ciclo completo é uma **cascata**: é preciso definir quando parar, quando continuar e como contabilizar o custo da escalada. |
| **DAAO** (Su et al., WWW 2026) | Dificuldade prevista guia a profundidade do workflow, a escolha de operadores e o roteamento de LLMs; política se ajusta pelo sucesso. | A profundidade das fases é uma variável: simples para tarefas fáceis, completo para difíceis; a política deve aprender com o resultado. |
| **Scaling test-time compute** (Snell et al., 2024) | Alocação “compute-optimal” por dificuldade do prompt; mais de 4× de eficiência contra best-of-N. | Investir rigor proporcional à dificuldade; uma profundidade fixa desperdiça em tarefas fáceis e falha nas difíceis. |
| **Route to Reason** (Pan et al., WWW 2026) | Roteia modelo **e** estratégia de raciocínio pela dificuldade, com >60% de redução de tokens. | O roteamento não escolhe só “quem executa”; escolhe a **estratégia** (trivial, agile, completo, plano). |
| **Survey de roteamento e cascata** (Moslem e Kelleher, TMLR 2026) | Organiza o espaço por **quando** a decisão é tomada, **que sinais** usa e **como** é calculada; sistemas práticos combinam paradigmas. | O FIT precisa declarar quando mede (FIT/DECLARE), quais sinais usa e como a decisão é calculada; não misturar tudo num único score opaco. |
| **Evaluating Escalation Signals** (Pishehvar et al., 2026) | Sinal de dificuldade “cru” pode apenas refletir a dificuldade aparente; é preciso controle, múltiplas definições de sucesso e atenção ao custo real da amostragem. | Medir **falso escalonamento** e **escalonamento perdido**; não confiar só em autoavaliação ou em “o agente achou complexo”. |

#### 3.7.2 Processo mínimo e orquestração

| Fonte | Achado central | Implicação para o Kata |
|---|---|---|
| **Agentless** (Xia et al., 2024) | Um pipeline fixo e simples (localizar, reparar, validar) superou agentes complexos no SWE-bench Lite a custo muito menor. | **Processo mínimo suficiente**: o ciclo completo precisa justificar o custo; complexidade não é sinal de rigor. |
| **Task-to-Model Optimization** (Manoharan et al., 2026) | Classifica tarefas de codificação por categoria e dificuldade, otimiza custo por tarefa concluída e propõe transição em **shadow mode** antes do roteador inteligente. | O Kata deve medir custo por tarefa concluída (não só “passou”), começar recomendando em sombra e só depois automatizar. |
| **AFlow** (Zhang et al., 2025) | Workflows de agentes podem ser gerados/otimizados automaticamente; modelos menores superam GPT-4o em tarefas específicas a 4,55% do custo. | A organização das fases é uma variável de projeto; vale testar conjuntos de fases alternativos, não apenas um ciclo fixo. |

#### 3.7.3 Tailoring de processo e risco

| Fonte | Achado central | Implicação para o Kata |
|---|---|---|
| **Boehm e Turner** (Computer, 2003) | O equilíbrio entre ágil e plan-driven é **baseado em risco**, não em ideologia; fatores como criticidade, tamanho da equipe, dinamismo e cultura decidem a mistura. | Risco é a variável de primeira classe; tamanho do projeto entra como contexto, não como destino. |
| **Situational Method Engineering** (Henderson-Sellers et al., 2014) | Métodos são construídos selecionando e montando **fragmentos de método** conforme a situação do projeto. | As fases do Kata são fragmentos: a rota deve selecionar um **conjunto de fases**, não apenas um dos três nomes de ciclo. |
| **Risk-based testing** (Felderer e Schieferdecker, 2014) | A avaliação de risco orienta planejamento, desenho, execução e avaliação de testes; o esforço acompanha o risco. | A profundidade da verificação (`smoke`, `targeted`, `full`, `adversarial/JUDGE`) deve seguir o risco, não só o gate de coverage. |
| **Task complexity** (Liu e Li, 2012) | Complexidade tem múltiplas dimensões; é preciso separar complexidade objetiva (estrutura, recursos) de dificuldade subjetiva percebida. | Medir tamanho (objetivo) e incerteza/novidade (subjetivo); registrar confiança e unknowns, não só arquivos/linhas. |

#### 3.7.4 Síntese: princípios para a régua do Kata

1. **Rota mais barata que atende à barra de qualidade.** O objetivo não é
   maximizar rigor; é minimizar custo sujeito a um critério de aceitação.
2. **Escalar por sinal observado, não por tamanho previsto.** A rota curta
   roda primeiro e escala quando a verificação falha, o diff estoura o
   limite ou um promotor de risco aparece.
3. **Dificuldade é multidimensional.** Tamanho, risco, novidade, acoplamento
   e capacidade de verificação são sinais distintos; um único número esconde
   informação.
4. **Processo mínimo suficiente.** O ciclo completo precisa justificar o
   custo; não usar o processo mais caro como default de segurança.
5. **Risco define a profundidade da verificação.** Coverage não é sinônimo
   de rigor; auth, schema, deploy e API pública exigem verificação
   adversarial independentemente do tamanho.
6. **Fases são fragmentos de método.** A saída do FIT deve ser um conjunto
   de fases/artefatos, não apenas “agile” ou “completo”.
7. **Medir e calibrar.** Falso escalonamento, escalonamento perdido, custo
   por tarefa concluída e qualidade precisam ser registrados; a política
   começa em sombra e só é automatizada depois de evidência.

---

## 4. Estratégia de dimensionamento proposta

### 4.1 Duas dimensões base, mais perfil e risco

A decisão de rota deve combinar quatro grupos de sinal:

1. **Contexto do projeto (P):** quanto código, quantos módulos, quantas
   stacks e qual o risco estrutural.
2. **Tamanho da mudança (C):** quantos arquivos e linhas, quantos módulos,
   se cruza fronteira de serviço ou de camada.
3. **Perfil da tarefa e risco:** tipo (bugfix/feature/refactor/docs/infra),
   novidade, acoplamento, criticidade e promotores de risco.
4. **Capacidade de verificação e barra de qualidade:** full, partial,
   observational ou none; gate, gate+judge, observação ou manual.

O contexto **não escolhe o ciclo sozinho**. Ele ajusta o custo de
exploração, a necessidade de plano e o nível de verificação. O tamanho da
mudança define a rota base. Perfil, risco e capacidade de verificação
promovem, rebaixam ou bloqueiam a rota.

### 4.2 Faixas de contexto do projeto

| Faixa | Critério operacional | Consequência para a rota |
|---|---|---|
| **P-S** | ≤5 mil linhas de produção e ≤30 arquivos | contexto barato; a mudança domina a decisão |
| **P-M** | ≤20 mil linhas e ≤100 arquivos | exploração moderada; exigir leitura dos callers em mudanças M+ |
| **P-L** | ≤60 mil linhas e ≤250 arquivos | contexto caro; mudança em arquivo central promove um nível |
| **P-XL** | >60 mil linhas ou >250 arquivos, ou múltiplos serviços | exigir plano para mudanças M+; mudança transversal vira decomposição |

Métricas para calcular a faixa, na ordem: linhas de produção, arquivos de
produção, número de stacks, número de serviços/pacotes, existência de suíte
e gate. O cálculo deve excluir vendor, gerados, `.kata/`, docs, `node_modules`
e caches.

### 4.3 Faixas de mudança

| Faixa | Critério inicial | Rota base |
|---|---|---|
| **C-T — trivial** | 1 arquivo, <10 linhas, sem busca e sem comportamento novo | trivial + verificação óbvia |
| **C-S — pequena** | 2–5 arquivos ou <200 linhas | `kata-agile` |
| **C-M — média** | 6–15 arquivos ou 200–600 linhas | ciclo completo |
| **C-L — grande** | 16–30 arquivos ou 600–1.500 linhas | ciclo completo + `--plan` |
| **C-XL — extra** | >30 arquivos, >1.500 linhas ou fronteira de serviço | `--plan` + decomposição; ciclo completo por subtarefa |

Os limites são **hipóteses iniciais**. A distribuição observada (mediana 4,
p75 7, p90 13) sugere que a faixa C-S deve capturar a maioria das tarefas
rotineiras e que C-M começa onde o `kata-agile` já escala hoje.

### 4.4 Matriz de decisão

Legenda: **T** = trivial, **A** = `kata-agile`, **F** = ciclo completo,
**P** = `plan-first` + ciclo completo, **D** = decomposição em subtarefas.

| Mudança \ Projeto | P-S | P-M | P-L | P-XL |
|---|---|---|---|---|
| **C-T** | T | T | T se não tocar arquivo central; senão A | A + leitura de contexto |
| **C-S** | A | A | A + leitura de callers | A + risco; se central, F |
| **C-M** | F | F | F; P se cruzar módulo | P + F |
| **C-L** | P + F | P + F | P + F | P + F |
| **C-XL** | P + D | P + D | P + D | P + D + JUDGE obrigatório |

Essa matriz mantém a decisão do `kata-agile` explícita: o FIT **recomenda**,
mas não troca a skill sozinho. A recomendação aparece no relatório do FIT
(“esta tarefa cabe em C-S; o ciclo curto é apropriado”) e o usuário escolhe.

### 4.5 Promotores de risco

Cada item abaixo promove a mudança um nível (C-S → C-M, C-M → C-L etc.):

- ação irreversível: push, deploy, publish, migração de dados;
- schema, migração ou alteração de dados persistidos;
- autenticação, autorização, criptografia ou segredo;
- API pública, contrato externo ou formato de arquivo consumido por terceiro;
- mudança que cruza serviço, pacote ou camada;
- arquivo gerado/vendorizado ou configuração de build;
- projeto sem verificação objetiva (sem lint/teste/coverage confiável);
- gate de cobertura ≥90 ou suíte instável;
- arquivo central (entrypoint, roteador, modelo de dados, configuração de
  deploy) mesmo com diff pequeno.

Com **dois ou mais** promotores, a rota mínima é `P` (plano + ciclo
completo), independentemente do tamanho.

### 4.6 Capacidade de verificação

| Capacidade | Critério | Efeito |
|---|---|---|
| **V-full** | lint + teste + coverage declarados e confiáveis | régua normal |
| **V-partial** | lint/teste sem coverage, ou coverage instável | C-M+ exige ciclo completo; C-S pode usar agile com `done` explícito |
| **V-observational** | smoke HTTP/CLI, `bash -n`, `py_compile`, inspeção | `plan-first` ou `research`; não declarar “pronto” sem observação reproduzível |
| **V-none** | nenhuma verificação objetiva | `plan-first`/`question`; a tarefa não deve fingir gate |

Projetos V-none/V-observational não devem receber `code-loop` por padrão só
porque o diff é pequeno. O `done` precisa nomear a observação que substitui
o teste.

### 4.7 O que registrar no YAML

Para que a régua seja auditável, o FIT deve gravar um bloco de contexto e um
bloco de mudança (proposta de schema aditivo, compatível com tarefas
antigas):

```yaml
fit:
  project:
    profile: M            # S | M | L | XL
    prod_loc: 11233
    prod_files: 65
    test_files: 54
    stacks: [python]
    verification: full    # full | partial | observational | none
    gate: 70
    commands_declared: true
  change:
    files: 4
    lines: 120
    modules: 2
    risk_flags: []
  task_profile:
    kind: bugfix          # bugfix | feature | refactor | docs | infra | review
    domain: coding
    novelty: low          # low | medium | high
    coupling: local       # local | module | service | cross-service
    criticality: normal   # low | normal | high | critical
  quality_bar: gate       # gate | gate+judge | observational | manual
  acceptance_signal: verify-task
  confidence: high        # high | medium | low
  verification_depth: full  # smoke | targeted | full | adversarial
  phase_set: [fit, think, verify, report]  # fragmentos efetivamente usados
  cycle: agile            # trivial | agile | full | plan-first | research | question
  recommended_cycle: agile
  route_policy_version: "1"
  reason: "C-S em projeto P-M; sem promotores de risco; V-full"
```

O `fit.change` deve ser recalculado no DECLARE/SURGICAL, porque o diff real
só existe depois do código; o `fit.cycle` registra o que foi efetivamente
usado. Sem isso, não há como comparar recomendação com execução.

### 4.8 Sinal de aceitação e barra de qualidade

A rota não termina quando o código fica pronto; termina quando um sinal
observável confirma que a rota foi suficiente. A inspiração é a cascata do
AutoMix/FrugalGPT e a ideia de “barra de qualidade” do RouteLLM:

| Rota | Barra de qualidade | Sinal de aceitação | Escala quando |
|---|---|---|---|
| Trivial | mudança é óbvia e localizada | lint/teste específico do arquivo, releitura do span | o sinal falha ou o diff passa de 1 arquivo/10 linhas |
| `kata-agile` | `done` verificável e gate do projeto | `kata --verify-task` ou comando equivalente | VERIFY falha, diff passa de 5 arquivos/200 linhas, risco aparece |
| Ciclo completo | `done` + gate + revisão de intenção | `kata --verify-task` + `--audit` | risco alto, mudança cross-service ou verificação inconclusiva |
| Plano/decomposição | subtarefas com `done` próprio | verificação por subtarefa + JUDGE no agregado | qualquer subtarefa estoura seu próprio limite |

Regras:

1. **Começar pela rota mais barata que atende à barra.** Não começar pelo
   ciclo completo “por segurança”.
2. **Escalar por sinal observado.** Falha de verificação, diff acima do
   limite, promotor de risco ou confiança baixa — não “o agente achou
   complexo”.
3. **Registrar o resultado da escalada.** Uma escalada que não melhora o
   resultado é custo sem qualidade; uma rota curta que passa com sinal fraco
   é risco não medido.
4. **No modo não interativo, usar o sinal disponível.** Sem terminal, o
   `--criterion-met`/`--no-criterion-met` é o sinal; não presumir sucesso.

### 4.9 Perfil da tarefa e profundidade de verificação

Tamanho e risco não esgotam a decisão. Duas tarefas de 4 arquivos podem ter
dificuldades diferentes conforme o tipo, a novidade e o acoplamento:

```yaml
task_profile:
  kind: refactor        # bugfix | feature | refactor | docs | infra | review
  domain: coding
  novelty: high         # low | medium | high
  coupling: service     # local | module | service | cross-service
  criticality: high     # low | normal | high | critical
```

O perfil ajusta a rota:

- **bugfix** exige TWIN CHECK e INTENT mesmo em mudança pequena;
- **feature** em domínio conhecido pode usar `kata-agile`; feature nova em
  projeto P-L/XL promove para ciclo completo;
- **refactor** com `coupling: service` promove para plano + ciclo completo;
- **docs** pode pular INTENT e usar verificação de links/build;
- **infra** exige AUTH e ciclo completo, independentemente do diff;
- **review** é `question`/`research`, sem edição.

A profundidade da verificação deve ser explícita:

| Profundidade | Quando | O que roda |
|---|---|---|
| `smoke` | C-T, docs, mudança local | lint do arquivo, teste específico, releitura |
| `targeted` | C-S, bugfix localizado | lint + subconjunto de testes + `done` |
| `full` | C-M/C-L, feature/refactor | gate completo do projeto + `--audit` |
| `adversarial` | risco alto, C-XL, auth/schema/deploy | gate completo + `--judge` + TWIN CHECK |

Isso é o equivalente, no Kata, ao que a literatura de risco chama de
“esforço de teste proporcional ao risco”: coverage não substitui julgamento
de risco.

### 4.10 Calibração, sombra e avaliação

A régua não deve ser apenas uma tabela escrita à mão. A literatura de
roteamento mostra que políticas fixas são um ponto de partida, não o fim:

1. **Política transparente primeiro.** Versão 1 = faixas + risco + sinal de
   aceitação, com `route_policy_version`. Nada de modelo opaco.
2. **Shadow mode.** O FIT calcula `recommended_cycle`, mas o usuário escolhe
   `cycle`; o sistema registra a diferença. É a transição em sombra proposta
   pelo T2MO.
3. **Replay histórico.** Usar os 2.508 registros como amostra inicial,
   com as ressalvas da seção 2, para medir:
   - **falso escalonamento:** rota cara usada sem ganho de qualidade;
   - **escalonamento perdido:** rota curta que falhou e precisou do ciclo
     completo;
   - **custo por tarefa concluída:** interações, comandos, tempo/tokens
     quando disponíveis;
   - **qualidade:** gate, `--audit`, veredito do JUDGE e retrabalho.
4. **Comparar com controles.** Medir a política contra “sempre agile”,
   “sempre completo” e “sempre por tamanho”; sem controle, um sinal que só
   acompanha a dificuldade aparente parece bom (a lição do artigo de
   escalação).
5. **Só então automatizar.** A recomendação vira decisão automática apenas
   quando o replay mostrar ganho consistente e a taxa de escalonamento
   perdido estiver aceitável. Até lá, o `kata-agile` continua explicitamente
   escolhido.

### 4.11 Validação inicial em amostra real

Para testar a régua antes de transformá-la em código, foram escolhidas nove
tarefas aprovadas de projetos e tamanhos diferentes, com `surgical.files`
preenchido. A comparação é entre a **rota registrada** e a **rota proposta**
pela tabela 4.3/4.4. Não há duração nem linhas de diff no histórico, então a
leitura é qualitativa.

| Projeto / tarefa | Arquivos | Projeto | Rota real | Faixa proposta | Observação |
|---|---:|---|---|---|---|
| `kanso/c1-coverage-script` | 1 | M | `code-loop` | C-T/C-S | 1 arquivo não basta para trivial: faltam linhas; sem elas, o default seguro é C-S. |
| `kenshin/revisao-conciliacao` | 2 | S | `plan-first` | C-S/agile | A rota real foi plano, não agile: o tipo da tarefa (investigação) importa mais que o tamanho. |
| `kenshin/adiamento-nobreak` | 3 | S | `code-loop` | C-S/agile | `fit.trivial: true` com 3 arquivos: evidência direta do P0-2. |
| `yomuPDF/yomu-034-navegacao-entre-areas` | 5 | M | `code-loop` | C-S/agile | A faixa mais comum do histórico; rota completa pode ser over-processing. |
| `yomuPDF/yomu-007-esquema-cache` | 7 | M | `code-loop` | C-M/full | Alinhado à proposta; schema/cache já pede cuidado. |
| `yomuOS/m2b-secret-service-passphrase` | 10 | M | `code-loop` | C-M/full | Alinhado; auth/secret é promotor de risco. |
| `tsuzuri/consistencia-do-catalogo` | 15 | M | `code-loop` | C-M/full | Fronteira C-M/C-L; precisa de plano se cruzar módulo. |
| `kokoro/endurece-autenticacao` | 20 | M | `code-loop` | C-L/full + plano | Auth com 20 arquivos: o risco já exigiria plano/JUDGE mesmo se o diff fosse menor. |
| `matsuri/104-administracao-web-com-escopo-por-evento` | 30 | XL | `code-loop` | C-L/full + plano | Projeto XL e 30 arquivos: candidato a decomposição, não a uma tarefa única. |

Leituras:

1. **Nenhuma das nove tarefas registrou `kata-agile`**; todas usaram
   `code-loop` ou `plan-first`. Isso não prova over-processing, mas mostra
   que o ciclo curto não é a rota observada na prática.
2. **A contagem de arquivos sozinha não separa C-T de C-S.** É preciso
   `fit.change.lines`; sem linhas, a recomendação de 1 arquivo deve ser C-S,
   não trivial.
3. **O tipo da tarefa muda a rota.** `revisao-conciliacao` (2 arquivos) foi
   `plan-first`; o perfil `kind: review` ou `research` deve prevalecer sobre
   o tamanho.
4. **Os casos de 7–15 arquivos alinham com o ciclo completo**; os de 20–30
   pedem plano/decomposição, especialmente com auth ou projeto XL.
5. **A validação não mede custo.** Para decidir se a rota curta “basta”, é
   preciso registrar duração/interações e comparar com o resultado; é
   exatamente o P2-3.

---

## 5. Itens de roadmap que esta análise sustenta

**Esforço:** S = até 1 dia; M = 2–4 dias; L = 5–10 dias; XL = mais de 10
dias. São estimativas preliminares, não compromissos de cronograma.

**Evidência:** referência ao código, teste, dado ou task que sustenta o
item. **Aceite:** verificável por teste, comando ou revisão, não por
impressão.

Este backlog parte do estado da **0.18.0** e foi entregue na **0.19.0**.
Itens já entregues — como `--init-config`, `--stamp`, `--audit`, `--judge` e
o ciclo curto `kata-agile` — não aparecem como trabalho novo; quando são
citados, é como dependência ou ponto de extensão. Decisões já registradas em
tasks `approved` não são reabertas.

### 5.1 P0 — coerência, segurança e contrato de escalonamento

#### P0-1 — Unificar a escada de tamanho

- **Evidência:** `src/kata/fit.py:20,100-105` define trivial como ≤1
  arquivo/<10 linhas; `src/kata/judge.py:1397-1398,1415-1463` tolera <10
  arquivos/<100 linhas quando `surgical.files` está vazio;
  `phases/kata-agile.md:72` escala acima de 5 arquivos/200 linhas. Os três
  limites aparecem no exemplo de 3 arquivos/80 linhas da seção 3.3.
- **Impacto:** alto. Elimina incentivos contraditórios: uma tarefa pode ser
  “não trivial” no FIT, “agile” no ciclo curto e “trivial tolerada” no JUDGE.
  Sem isso, a régua nova nasce com três fontes de verdade.
- **Esforço:** M.
- **Aceite:** uma única fonte de constantes/faixas usada por `fit.py`,
  `judge.py` e `phases/kata-agile.md`; testes cobrindo 1, 3, 5 e 10
  arquivos; `--audit` ou `--judge` sinaliza divergência entre a faixa
  declarada e o diff medido; README/DOCUMENTATION atualizados.
- **Depende de:** decisão do usuário sobre os limiares da seção 4.3.

#### P0-2 — Validar `fit.trivial` contra o diff medido

- **Evidência:** `src/kata/judge.py:1256` desliga `hunt_scope_creep` quando
  `fit.trivial=true` e não há arquivos declarados; `:1443` retorna sem
  validar quando há arquivos declarados. Das 82 tarefas com
  `fit.trivial: true`, 47 têm mais de um arquivo e 10 têm 4–10 arquivos
  (seção 3.4). Os testes em `tests/test_judge.py:650-730` fixam a tolerância
  atual.
- **Impacto:** alto. Fecha o caminho em que a flag de trivialidade pula
  SURGICAL e escapa de escopo; ao mesmo tempo, preserva o caso legítimo de
  “trivial-borda” (ex.: recriar `.venv`).
- **Esforço:** M.
- **Aceite:** `fit.trivial=true` sempre confrontado com arquivos/linhas
  medidos; campo `trivial_kind: borda` exige justificativa e aceita até
  C-S (5 arquivos/200 linhas); JUDGE emite `triviality_claim` mesmo com
  `surgical.files` preenchido quando o diff excede a faixa; testes para 1,
  3, 10 e 100 arquivos/linhas.
- **Migração das 82 tarefas históricas:** tarefas antigas sem
  `trivial_kind` são lidas como `strict`. Um script one-off, por projeto,
  deve: (1) listar `fit.trivial=true` sem `trivial_kind`; (2) gravar
  `trivial_kind: borda` quando `surgical.files` tiver 2–5 arquivos e
  `fit.reason` não estiver vazio; (3) marcar `trivial:false` e reabrir a
  task quando houver mais de 5 arquivos ou reason vazio. O script é local
  (`.kata` é ignorado) e deve rodar com backup.
- **Migração executada em 2026-12-10:** `scripts/migrate_trivial_tasks.py`
  (com `--dry-run`/`--apply` e backup) encontrou 82 tarefas: 46 receberam
  `trivial_kind: borda`, 1 (`ami/venv-rebuild`, 8 arquivos) foi marcada
  `trivial: false` para revisão e 35 continuam `strict`. Backups em
  `.kata/.backup-trivial-<timestamp>/` de cada projeto.
- **Depende de:** P0-1.
- **Estado:** implementado no commit `958ac4c`; `--verify-task` passou com
  coverage 95,0% e o `--audit` ficou limpo.

#### P0-3 — Registrar a decisão de rota completa

- **Evidência:** `src/kata/cli.py:1792-1805` cria o template de `fit` com
  apenas `trivial`, `route`, `reason`, `answered` e `skipped`; nenhum dos
  2.508 registros tem `fit.cycle` (seção 3.5), então `kata-agile` e
  `code-loop` são indistinguíveis.
- **Impacto:** alto. Sem registrar contexto, mudança, perfil, barra, sinal,
  confiança, profundidade, fases e ciclo, não há como auditar a decisão,
  medir adoção do ciclo curto ou rodar replay/shadow mode.
- **Esforço:** M.
- **Aceite:** template e `_step_fit` gravam `fit.project`, `fit.change`,
  `fit.task_profile`, `fit.quality_bar`, `fit.acceptance_signal`,
  `fit.confidence`, `fit.verification_depth`, `fit.phase_set`, `fit.cycle`,
  `fit.recommended_cycle` e `route_policy_version`; schema aceita tarefas
  antigas com defaults; `tests/test_schema_contract.py` cobre as chaves;
  `--report` exibe o bloco sem quebrar; `--audit` lê o bloco.
- **Depende de:** —. Este item define o schema; P1-1 e P1-2 preenchem o
  conteúdo depois.

#### P0-4 — Definir o contrato de escalonamento

- **Evidência:** `phases/kata-agile.md:67-81` tem gatilho de escalonamento,
  mas o FIT trivial e o ciclo completo não têm sinal de aceitação explícito;
  a escalada do agile já é por diff, domínio, ação irreversível e falha de
  VERIFY. A literatura (AutoMix, FrugalGPT) mostra que escalar sem sinal
  observado é custo sem qualidade.
- **Impacto:** alto. Reduz over-processing em tarefas pequenas e evita que
  uma rota curta “passe” com sinal fraco; dá ao usuário uma regra objetiva
  para aceitar a escalada.
- **Esforço:** M.
- **Aceite:** contrato documentado com estados (rota inicial → sinal →
  escalada/parada); `acceptance_signal` por rota; gatilhos medidos
  (VERIFY falhou, diff acima do limite, risco, confiança baixa); stop rule
  explícita; testes de escalada e de não escalada; `--audit` detecta
  escalonamento perdido.
- **Depende de:** P0-3.
- **Estado:** implementado no commit `d2f5e4f`; `--verify-task` passou com
  coverage 95,0% e o `--audit` ficou limpo.

#### P0-5 — Tornar risco e AUTH obrigatórios

- **Evidência:** `phases/kata.md:515` exige AUTH para ação irreversível;
  `phases/kata-agile.md:74` já manda escalar push/deploy/publish/migração;
  `src/kata/cli.py:1405-1416` detecta `auth.action_taken`. O risco de
  auth/schema/deploy não é considerado no FIT nem no gate de coverage.
- **Impacto:** alto. Nenhum diff pequeno pode rebaixar uma ação
  irreversível, mudança de schema, auth, deploy ou API pública. É a
  aplicação direta de Boehm e Turner e de risk-based testing.
- **Esforço:** S/M.
- **Aceite:** `fit.risk_flags` inclui auth/schema/deploy/API pública;
  qualquer flag força ciclo completo + AUTH e, para risco alto, `--judge`;
  testes provam que `fit.trivial=true` ou diff de 1 arquivo não rebaixam;
  documentação da matriz de risco atualizada.
- **Depende de:** P0-1.
- **Estado:** implementado no commit `ee6c53f`; `--verify-task` passou com
  coverage 95,0% e o `--audit` ficou limpo.

### 5.2 P1 — roteamento por contexto, perfil e verificação

#### P1-1 — Medir o contexto do projeto no FIT

- **Evidência:** o template de `fit` não tem métricas de projeto
  (`src/kata/cli.py:1792-1805`); 24 dos 51 projetos não têm
  `.kata/config.yaml` e os gates variam de 60 a 90 (seção 3.6). O documento
  já mostra que 5 projetos concentram a maior parte do código.
- **Impacto:** alto. O mesmo diff de 4 arquivos tem custo e risco diferentes
  em `shiho` (4,7k linhas) e `seiryu` (186k). Sem contexto, a régua trata
  os dois como iguais.
- **Esforço:** L (contagem de arquivos/linhas + cache + testes).
- **Aceite:** `fit.project` grava `profile`, `prod_loc`, `prod_files`,
  `test_files`, `stacks`, `verification`, `gate` e
  `commands_declared`; cálculo exclui vendor/gerados/`.kata`/`node_modules`;
  cache invalidado por commit; testes com fixtures S/M/L/XL; `--profile`
  reutiliza o mesmo cálculo.
- **Depende de:** P0-3.
- **Estado:** implementado nos commits `34a95d1` + `2679502`; `--verify-task` passou com
  coverage 95,0% e o `--audit` ficou limpo.

#### P1-2 — Adicionar perfil da tarefa e barra de qualidade

- **Evidência:** o schema só tem `domain`; não distingue bugfix, feature,
  refactor, docs, infra ou review. A seção 4.9 mostra por que duas tarefas
  de 4 arquivos podem ter dificuldades diferentes; T2MO e DAAO usam
  categoria e dificuldade, não só tamanho.
- **Impacto:** alto. Evita que bugfix de auth e ajuste de copy no mesmo
  número de arquivos recebam a mesma rota; permite uma barra de qualidade
  explícita por tipo.
- **Esforço:** M.
- **Aceite:** `fit.task_profile` com `kind`, `domain`, `novelty`, `coupling`,
  `criticality`; `fit.quality_bar` com `gate`, `gate+judge`, `observational`
  ou `manual`; `fit.confidence`; validação no CLI; testes de combinações;
  documentação da matriz.
- **Depende de:** P0-3.
- **Estado:** implementado no commit `30dd0bd`; `--verify-task` passou com
  coverage 94,5% e o `--audit` ficou limpo.

#### P1-3 — Recomendar a rota, não trocar a skill

- **Evidência:** `phases/kata-agile.md:13-18` diz explicitamente que o ciclo
  curto não se escolhe sozinho e que a decisão é do usuário. A proposta de
  sizing não pode violar essa decisão.
- **Impacto:** médio. Mantém controle humano e evita que um classificador
  automático desvie tarefa grande para o ciclo curto.
- **Esforço:** S.
- **Aceite:** FIT imprime `recommended_cycle` e a justificativa; `cycle`
  registra a escolha efetiva; nenhuma skill é trocada automaticamente;
  `--audit` compara recomendação e execução; docs deixam a regra explícita.
- **Depende de:** P0-3 e P1-2.
- **Estado:** implementado no commit `ea3ff05`; `--verify-task` passou com
  coverage 94,5% e o `--audit` ficou limpo.

#### P1-4 — Alinhar o gatilho do `kata-agile` e reavaliar no DECLARE/SURGICAL

- **Evidência:** `phases/kata-agile.md:72` usa 5 arquivos/200 linhas;
  `:161` manda reavaliar no DECLARE. O FIT do ciclo completo só mede no
  início (`src/kata/cli.py:672`), antes de o diff existir.
- **Impacto:** médio. O diff cresce durante a execução; sem reavaliação, a
  rota curta pode terminar maior que o limite que a autorizou.
- **Esforço:** S/M.
- **Aceite:** limite compartilhado com P0-1; FIT, DECLARE e SURGICAL
  recalculam `fit.change`; escalada automática para o ciclo completo quando
  o limite estoura; testes de diff que cresce; mensagem objetiva ao usuário.
- **Depende de:** P0-1 e P0-3.
- **Estado:** implementado no commit `2bb004c`; `--verify-task` passou com
  coverage 94,5% e o `--audit` ficou limpo.

#### P1-5 — Definir profundidade de verificação por risco

- **Evidência:** `src/kata/config.py:62` define papéis
  lint/typecheck/test/coverage; `src/kata/verify.py:817` roda o conjunto;
  apenas 4 projetos declaram `typecheck` e os gates variam de 60 a 90
  (seção 3.6). O VERIFY atual não tem noção de profundidade.
- **Impacto:** alto. Coverage alto não cobre auth, schema ou deploy; a
  verificação precisa acompanhar o risco, não só o número.
- **Esforço:** M.
- **Aceite:** `fit.verification_depth` com `smoke`, `targeted`, `full`,
  `adversarial`; mapeamento por tipo/risco; `--verify-task` e `--judge`
  respeitam a profundidade; testes provam que alto risco exige JUDGE;
  documentação da tabela 4.9.
- **Depende de:** P1-2 e P0-5.
- **Estado:** implementado no commit `db96469`; `--verify-task` passou com
  coverage 94,5% e o `--audit` ficou limpo.

#### P1-6 — Selecionar fragmentos de fase, não só o nome do ciclo

- **Evidência:** o ciclo completo tem 9 fases; `kata-agile` colapsa
  SIMPLIFY/INTENT/SURGICAL em DECLARE e TWIN/ARTIFACT em REPORT; docs-only
  pula INTENT. Não há registro de quais fases rodaram. SME e AFlow mostram
  que método é montagem de fragmentos, não um bloco fixo.
- **Impacto:** médio/alto. Permite rotas mais precisas para docs, bugfix,
  infra e review sem inventar um quarto ciclo inteiro.
- **Esforço:** L.
- **Aceite:** `fit.phase_set` com combinações válidas; cada combinação tem
  testes e documentação; `--report` e `--audit` mostram as fases efetivas;
  combinações inválidas são rejeitadas com mensagem; migração compatível.
- **Depende de:** P0-3 e P0-1.
- **Estado:** implementado no commit `716b697`; `--verify-task` passou com
  coverage 94,5% e o `--audit` ficou limpo.

### 5.3 P2 — observabilidade, calibração e avaliação

#### P2-1 — `kata --profile`/`--sizing`

- **Evidência:** não existe modo de perfil; `--doctor` só confere skills
  (`src/kata/report.py:301`), e o usuário descobre o tamanho do projeto
  quando o FIT já começou.
- **Impacto:** médio. Ajuda a escolher a rota antes de `kata --init` e a
  alimentar o `fit.project` com o mesmo cálculo.
- **Esforço:** M.
- **Aceite:** comando imprime perfil, métricas, gate, verificação e
  recomendação; `--json` com objeto estável; testes de fixture; docs;
  reutiliza o cálculo de P1-1.
- **Depende de:** P1-1 e P1-2.
- **Estado:** implementado no commit `5bef149`; `--verify-task` passou com
  coverage 94,5% e o `--audit` ficou limpo.

#### P2-2 — `--audit` graduar a adequação da rota

- **Evidência:** `src/kata/report.py:183` gradua fases
  (followed/skipped/faked/degraded), mas não compara `recommended_cycle`,
  `cycle`, tamanho medido e resultado.
- **Impacto:** médio. Sem isso, a régua não tem feedback: não se sabe se a
  rota curta foi suficiente ou se o ciclo completo foi desperdício.
- **Esforço:** M.
- **Aceite:** `--audit` emite achado de subdimensionamento (rota curta para
  mudança grande) e superdimensionamento (ciclo completo para 1 arquivo);
  compara com `fit.change` e `verify`; testes; docs; não altera o veredito
  do JUDGE.
- **Depende de:** P0-3 e P1-4.
- **Estado:** implementado no commit `1bb5903`; `--verify-task` passou com
  coverage 94,5%. O próprio `--audit` da task marcou
  `sobredimensionamento` (4 arquivos/50 linhas, recomendação `agile`,
  execução `full`) — a demonstração ao vivo do que o P2-2 passou a detectar.

#### P2-3 — Shadow mode, replay e controles

- **Evidência:** 2.508 tarefas, mas 145 com `fit.skipped` e 187 com
  `think.skipped` (seção 2.2); não há duração nem linhas reais. T2MO propõe
  transição em shadow mode antes do roteador inteligente.
- **Impacto:** alto. Permite calibrar a política com evidência e evitar
  overfitting ao histórico local antes de automatizar qualquer decisão.
- **Esforço:** L.
- **Aceite:** script de replay produz relatório com política v1, controles
  (“sempre agile”, “sempre completo”, “sempre por tamanho”), métricas de
  falso escalonamento, escalonamento perdido e custo por tarefa concluída;
  `route_policy_version` gravado; nenhuma automação por padrão.
- **Depende de:** P0-3, P1-4 e P2-2.
- **Estado:** implementado no commit `ed8f2a5`; o relatório
  `docs/replay-routing-v1.md` foi gerado com 2.524 tarefas. A task também
  foi marcada como `sobredimensionamento` pelo próprio audit (5 arquivos,
  recomendação `agile`, execução `full`) — novo exemplo ao vivo do P2-2.
  **Correção (code-review-round-14, R14-1):** falso positivo. O diff foi
  medido contra HEAD depois do commit (0/0/T); `ed8f2a5` tem 5 arquivos e
  568 linhas, faixa M, e `full` era a rota certa. Desde a R14-7 o
  sobredimensionamento é nota, não `degraded`.

#### P2-4 — Documentar a régua por faixa

- **Evidência:** o README/DOCUMENTATION explicam `kata-agile`, mas não dão
  exemplos de tarefa S/M/L/XL nem dizem quando pedir cada ciclo; a escolha
  do ciclo curto é explícita e depende do usuário.
- **Impacto:** médio. Reduz erro de adoção e alinha expectativa sobre o que
  é “tarefa pequena”.
- **Esforço:** S.
- **Aceite:** quatro exemplos (S/M/L/XL) no README ou DOCUMENTATION, cada
  um com rota recomendada, sinal de aceitação e critério de pronto; revisão
  cruzada com a tabela 4.4; links para `kata-agile` e `--plan`.
- **Depende de:** P0-1 e P1-2.
- **Estado:** implementado no commit `18fdc58`; exemplos em README e
  DOCUMENTATION, verificação `targeted` e `--audit` limpo.

#### P2-5 — Publicar o experimento de calibração

- **Evidência:** a seção 2.2 lista as limitações do histórico; não há
  relatório empírico da política. A literatura de roteamento/avaliação
  (survey, escalation signals) exige controle e transparência.
- **Impacto:** médio. Sem relatório, a régua fica sendo opinião com tabela;
  com relatório, vira decisão reproduzível e criticável.
- **Esforço:** M.
- **Aceite:** relatório com política v1, amostra, controles, resultados,
  limitações e recomendação de próxima iteração; link a partir do roadmap;
  dados brutos ou script de reprodução versionados.
- **Depende de:** P2-3.
- **Relatório:** [`calibracao-routing-v1.md`](calibracao-routing-v1.md);
  dados brutos em [`replay-routing-v1.json`](replay-routing-v1.json).
- **Estado:** implementado no commit `073a7a2`; verificação targeted e
  `--audit` limpo.

### 5.4 Tasks P0 criadas

As cinco tasks P0 foram criadas em `.kata/` com FIT e THINK preenchidos
(`route: code-loop`). Elas são locais porque `.kata/*` é ignorado pelo Git
neste repositório; o roadmap é o registro versionado.

| Item | Task | Status | Evidência |
|---|---|---|---|
| P0-1 | `.kata/p0-1-escada-de-tamanho.yaml` | `approved` | commit `4575f4b`, gate verde, audit limpo |
| P0-2 | `.kata/p0-2-validar-trivialidade.yaml` | `approved` | commit `958ac4c`, gate verde, audit limpo |
| P0-3 | `.kata/p0-3-registrar-decisao-rota.yaml` | `approved` | commit `4575f4b`, gate verde, audit limpo |
| P0-4 | `.kata/p0-4-contrato-escalonamento.yaml` | `approved` | commit `d2f5e4f`, gate verde, audit limpo |
| P0-5 | `.kata/p0-5-risco-e-auth.yaml` | `approved` | commit `ee6c53f`, gate verde, audit limpo |

P0-1 e P0-3 foram implementados juntos no commit `4575f4b`; P0-2 veio no
commit `958ac4c`; P0-4 no commit `d2f5e4f`; P0-5 no commit `ee6c53f`. O gate
de coverage mediu 95,0% nos cinco e o `--audit` graduou
FIT/THINK/SURGICAL/VERIFY como followed.

### 5.5 Tasks P1 criadas

As seis tasks P1 existem em `.kata/` com FIT/THINK preenchidos. P1-1 foi
implementado; as demais permanecem em `think-complete` até a execução.

| Item | Task | Status | Evidência |
|---|---|---|---|
| P1-1 | `.kata/p1-1-contexto-do-projeto.yaml` | `approved` | commits `34a95d1` + `2679502`, gate verde, audit limpo |
| P1-2 | `.kata/p1-2-perfil-e-barra.yaml` | `approved` | commit `30dd0bd`, gate verde, audit limpo |
| P1-3 | `.kata/p1-3-recomendar-rota.yaml` | `approved` | commit `ea3ff05`, gate verde, audit limpo |
| P1-4 | `.kata/p1-4-reavaliar-rota.yaml` | `approved` | commit `2bb004c`, gate verde, audit limpo |
| P1-5 | `.kata/p1-5-profundidade-verificacao.yaml` | `approved` | commit `db96469`, gate verde, audit limpo |
| P1-6 | `.kata/p1-6-fragmentos-de-fase.yaml` | `approved` | commit `716b697`, gate verde, audit limpo |

P1 está completo. As cinco tasks P2 foram criadas; P2-1 foi implementado e
as demais permanecem em `think-complete`.

| Item | Task | Status | Evidência |
|---|---|---|---|
| P2-1 | `.kata/p2-1-profile-sizing.yaml` | `approved` | commit `5bef149`, gate verde, audit limpo |
| P2-2 | `.kata/p2-2-audit-rota.yaml` | `approved` | commit `1bb5903`, gate verde; audit flagged over-dimensioning |
| P2-3 | `.kata/p2-3-shadow-replay.yaml` | `approved` | commit `ed8f2a5`; relatório gerado; audit flagged over-dimensioning |
| P2-4 | `.kata/p2-4-docs-por-faixa.yaml` | `approved` | commit `18fdc58`, verificação targeted, audit limpo |
| P2-5 | `.kata/p2-5-experimento-calibracao.yaml` | `approved` | commit `073a7a2`, dados brutos versionados, audit limpo |

P2 está completo. Próximo passo: decidir a próxima versão a partir do roadmap.

---

## 6. Riscos e limites da abordagem

1. **Overfitting ao histórico local.** 2.508 tarefas não são uma amostra
   aleatória; muitas têm `fit.skipped`/`think.skipped` e `surgical.files`
   autodeclarado. A calibração precisa de validação por projeto e por stack,
   não de um único número global.
2. **Sinal de dificuldade enganoso.** O artigo de escalação mostra que um
   sinal “cru” de dificuldade pode apenas reproduzir a dificuldade aparente.
   Medir contra controles e registrar a definição de “escalada que
   funcionou”.
3. **Custo de medir contexto.** Calcular `prod_loc`/`prod_files` em repo
   grande pode ser caro; cache por commit e exclusão de vendor/gerados são
   necessários.
4. **Política opaca.** Se o roteador virar um classificador sem explicação,
   o usuário não consegue contestar; a v1 deve ser uma tabela auditável com
   `route_policy_version` e `reason`.
5. **Efeito de gaming.** Agentes podem declarar “trivial” ou “baixo risco”
   para evitar gates; a validação deve ser mecânica (diff medido, arquivos
   tocados), não auto-declarada.
6. **Migração de schema.** `fit.trivial` tem 82 registros; mudar o
   significado ou remover a chave exige migração/alias e compatibilidade com
   tarefas antigas.
7. **Risco de over-processing.** A literatura mostra pipelines simples
   vencendo agentes complexos; a régua não pode transformar “mais processo”
   em sinônimo de qualidade.

---

## 7. Questões em aberto para o roadmap

- **Limiares absolutos ou relativos à stack?** 200 linhas em Python e em
  shell têm custos de revisão diferentes; a régua deve ter ajuste por stack
  ou começar absoluta e calibrar depois?
- **Como tratar projetos documentais?** `kenshin`, `kakehashi`, `hanamaru`
  e `toji` têm pouca ou nenhuma linha de código; LOC não é a métrica certa.
  Usar número de arquivos, links e artefatos?
- **Como medir “arquivo central”?** Lista manual de paths por projeto,
  heurística por fan-in/imports ou marcação no `AGENTS.md`?
- **O `fit.trivial` deve ser mantido, renomeado ou eliminado?** Há 82
  registros históricos; migrar é necessário?
- **O `kata-agile` deve continuar explicitamente escolhido?** A análise
  sugere manter a escolha humana e apenas recomendar; confirmar com o
  usuário.
- **Qual o custo aceitável de contexto em P-XL?** `seiryu` tem vários
  serviços; o FIT deve carregar um mapa de serviços ou apenas o diff?
- **O perfil do projeto deve ser cacheado?** Recalcular em cada task é caro;
  cache em `.kata/profile.yaml` com invalidação por commit é uma opção.
- **`fit.confidence` é autoavaliada ou derivada?** A autoavaliação é barata,
  mas pode ser ruidosa; a literatura de escalação sugere controles
  independentes e múltiplas definições de sucesso.
- **Qual é a unidade de custo?** Interações, comandos, tempo, tokens ou
  tentativas? A proposta do T2MO é custo por tarefa concluída, com a
  escalada precificada; o Kata precisa escolher uma unidade que consiga
  medir localmente.
- **Como evitar vazamento no replay?** Separar por projeto e por período,
  não por tarefa aleatória; tarefas do mesmo projeto compartilham contexto,
  e o histórico tem fases puladas.
- **A política final é uma tabela ou um classificador?** Começar pela tabela
  auditável; um classificador só entra se o replay mostrar ganho e se a
  explicação continuar disponível.

---

## 8. Próximos passos

O backlog P0/P1/P2 foi implementado, verificado e publicado na **0.19.0**:

Publicado no PyPI em 2026-12-10: `kata-dev 0.19.0`
(wheel `aa80167...`, sdist `eabd39e...`), tag `v0.19.0` no commit
`cca9d0d`, instalação global e skills atualizadas para 0.19.0.

1. ~~Revisar a análise e a fundamentação externa com o usuário.~~ Concluído;
   limiares e escopo da v1 confirmados.
2. ~~Transformar os itens P0/P1/P2 em tasks separadas.~~ Concluído; as 16
   tasks estão em `.kata/` e o roadmap é o registro versionado.
3. ~~Completar o roadmap com as demais correções e melhorias.~~ Concluído.
4. ~~Rodar o replay histórico em shadow mode.~~ Concluído em
   [`replay-routing-v1.md`](replay-routing-v1.md), com 2.524 tarefas e os
   três controles.
5. **Validar a régua em uma amostra controlada.** O replay cobre o
   histórico, mas não há contrafactual nem amostra de rotas curtas. É o que
   falta antes de automatizar.
6. ~~Rodar `kata --audit` e `kata --task <nome> --judge` no roadmap.~~
   Concluído; o audit do roadmap ficou limpo.

A próxima iteração está descrita em
[`calibracao-routing-v1.md`](calibracao-routing-v1.md#7-próxima-iteração):
coletar linhas reais e custo por tarefa, refazer o replay com desfecho
comparável, rodar `kata-agile` em tarefas S reais e só então decidir sobre
automação.

---

## Apêndice A — Metodologia da contagem

- **Linhas de produção:** extensões `.py`, `.ts`, `.tsx`, `.js`, `.jsx`,
  `.mjs`, `.cjs`, `.go`, `.rs`, `.css`, `.html`, `.vue`, `.svelte`, `.sql`,
  `.sh`; excluindo arquivos de teste e diretórios de vendor/gerados.
- **Arquivos de produção:** mesma seleção, sem testes.
- **Testes:** caminhos em `tests/`, `test/`, `__tests__/`, `e2e/`, `spec/`,
  arquivos `test_*`, `*_test.py`, `*_test.go`, `*.test.*`, `*.spec.*`.
- **Tarefas:** todos os `.kata/*.yaml` exceto `config.yaml`, lidos com
  PyYAML; tarefas com YAML inválido foram ignoradas.
- **Faixas:** S/M/L/XL calculadas por `prod_loc` e `prod_files`; a
  classificação é uma aproximação de ordem de grandeza.

## Apêndice B — Amostra de projetos por faixa

| Faixa | Projetos representativos |
|---|---|
| S | `shiho`, `genkibot`, `kiban`, `kunai`, `takumi`, `kenshin`, `michi`, `mitasu`, `waza`, `migaki`, `toji` |
| M | `kata`, `miru`, `kakebo`, `shime`, `kintsugi`, `kotae`, `tegaki`, `kata-gauntlet`, `manabi`, `nagare`, `kaze`, `eizo`, `kata-system-one`, `ayumi`, `sumi`, `tsuzuri`, `kakushi`, `kokoro`, `baren`, `tsumugu`, `yomuOS`, `kachi`, `kanso`, `yomuPDF` |
| L | `ninja-apps.work`, `dogu-sh`, `mawari`, `mekiki`, `keiko`, `mushin`, `kaname`, `kai`, `shiori` |
| XL | `seiryu`, `mu-tsugu`, `koen`, `matsuri`, `ami` |

---

## 9. Referências

Pesquisa realizada em 2026-12-10. Os links levam ao arXiv, DOI ou PDF do
artigo.

1. **Aggarwal, P. et al.** AutoMix: Automatically Mixing Language Models.
   NeurIPS 2024. arXiv:2310.12963. <https://arxiv.org/abs/2310.12963>
2. **Ong, I. et al.** RouteLLM: Learning to Route LLMs with Preference Data.
   arXiv:2406.18665, 2024. <https://arxiv.org/abs/2406.18665>
3. **Chen, L.; Zaharia, M.; Zou, J.** FrugalGPT: How to Use Large Language
   Models While Reducing Cost and Improving Performance. arXiv:2305.05176,
   2023. <https://arxiv.org/abs/2305.05176>
4. **Su, J. et al.** Difficulty-Aware Agentic Orchestration for Query-Specific
   Multi-Agent Workflows. WWW 2026. arXiv:2509.11079.
   <https://arxiv.org/abs/2509.11079>
5. **Snell, C. et al.** Scaling LLM Test-Time Compute Optimally can be More
   Effective than Scaling Model Parameters. arXiv:2408.03314, 2024.
   <https://arxiv.org/abs/2408.03314>
6. **Pan, Z. et al.** Route to Reason: Adaptive Routing for LLM and Reasoning
   Strategy Selection. WWW 2026. arXiv:2505.19435.
   <https://arxiv.org/abs/2505.19435>
7. **Xia, C. S. et al.** Agentless: Demystifying LLM-based Software
   Engineering Agents. arXiv:2407.01489, 2024.
   <https://arxiv.org/abs/2407.01489>
8. **Manoharan, S. et al.** Task-to-Model Optimization for Enterprise LLM
   Coding Assistants: A Data-Driven Framework for Cost-Optimal Routing.
   arXiv:2608.08528, 2026. <https://arxiv.org/abs/2608.08528>
9. **Zhang, J. et al.** AFlow: Automating Agentic Workflow Generation.
   arXiv:2410.10762, 2024/2025. <https://arxiv.org/abs/2410.10762>
10. **Moslem, Y.; Kelleher, J. D.** Dynamic Model Routing and Cascading for
    Efficient LLM Inference: A Survey. TMLR 2026. arXiv:2603.04445.
    <https://arxiv.org/abs/2603.04445>
11. **Pishehvar, R.; Morandi, A.; Viswanathan, M.** Evaluating Escalation
    Signals for LLM Routing: Targets, Controls, and Five Ways to Fool
    Yourself. arXiv:2610.07354, 2026. <https://arxiv.org/abs/2610.07354>
12. **Boehm, B.; Turner, R.** Using Risk to Balance Agile and Plan-Driven
    Methods. Computer, 36(6), 57–66, 2003.
    DOI: 10.1109/MC.2003.1204376.
    <https://doi.org/10.1109/MC.2003.1204376>
13. **Henderson-Sellers, B.; Ralyté, J.; Ågerfalk, P. J.; Rossi, M.**
    Situational Method Engineering. Springer, 2014.
    DOI: 10.1007/978-3-642-41467-1.
    <https://doi.org/10.1007/978-3-642-41467-1>
14. **Felderer, M.; Schieferdecker, I.** A taxonomy of risk-based testing.
    International Journal on Software Tools for Technology Transfer, 16(5),
    559–568, 2014. arXiv:1912.11519. <https://arxiv.org/abs/1912.11519>
15. **Liu, P.; Li, Z.** Task complexity: A review and conceptualization
    framework. International Journal of Industrial Ergonomics, 42(6),
    553–568, 2012. DOI: 10.1016/j.ergon.2012.09.001.
    <https://doi.org/10.1016/j.ergon.2012.09.001>
