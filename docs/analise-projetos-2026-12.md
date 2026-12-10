# Análise dos projetos de `~/dev/ninja-apps` — 2026-12-10

**Status:** relatório de pesquisa e comparação; não é decisão de automação.

**Fonte:** [`scripts/analyze_projects.py`](../scripts/analyze_projects.py) para
projetos e tarefas, e [`scripts/replay_routing.py`](../scripts/replay_routing.py)
para o replay. Dados brutos em
[`analise-projetos-2026-12.json`](analise-projetos-2026-12.json).

**Escopo:** 51 projetos de primeiro nível, 40 com `.kata/`, **2.526 tarefas
válidas** (2.525 sem esta task de análise) e 37 YAMLs ilegíveis. A contagem
segue o Apêndice A do roadmap: `git ls-files` quando o projeto é a raiz do
repositório, exclusões de vendor/gerados/docs/caches, e leitura de todos os
`.kata/*.yaml` exceto `config.yaml`.

---

## 1. Resumo executivo

1. **O cenário de projetos não mudou.** Continuam 51 projetos, com a mesma
   distribuição **13 S / 24 M / 9 L / 5 XL**, 27 com `.kata/config.yaml`,
   4 declarando `typecheck` e os mesmos gates. Nenhum projeto cruzou faixa.
2. **O histórico cresceu 18 tarefas** (2.508 → 2.526): 16 tasks do backlog
   P0/P1/P2, 1 task de release e esta análise. Sem esta análise, o delta é
   +17. A distribuição de arquivos cirúrgicos quase não mudou; o p99 subiu de
   29 para 31 por causa das tasks de implementação.
3. **A migração de trivialidade funcionou.** `fit.trivial: true` caiu de 82
   para 81; 46 tasks agora têm `trivial_kind: borda`; 1
   (`ami/venv-rebuild`, 8 arquivos) foi marcada `trivial: false`; 35 seguem
   `strict` (0–1 arquivo).
4. **O schema novo está sendo usado, mas só nas tasks novas.** `fit.cycle`
   aparece em 19 tasks (0,75%), `fit.phase_set` não vazio em 5,
   `fit.change` em 11 e `route_policy_version` em 18. O campo falta em 2.507
   tasks (`cycle`), 2.515 (`change`) e 2.508 (`route_policy_version`).
5. **O replay quase não mudou.** `policy-v1`: 543 concordâncias (eram 541),
   2 escalonamentos perdidos (o mesmo) e 1.039 falsos candidatos (o mesmo).
   A conclusão da calibração continua: **não automatizar ainda**.
6. **Novo achado de ferramenta.** O `--verify-task` re-mede o diff da árvore,
   não a janela `base..HEAD`; em tarefa já commitada ele grava `0/T` e pode
   produzir falso `sobredimensionamento`. A task de release precisou ser
   corrigida à mão. Isso precisa ser corrigido antes de usar `fit.change`
   como evidência de calibração.

---

## 2. Método

- Listagem de diretórios de primeiro nível em `~/dev/ninja-apps`.
- `kata.profile.project_profile` com `use_cache=False`: código de produção,
  arquivos, testes, stacks, verificação, gate e comandos declarados. O
  cálculo exclui vendor, gerados, docs, `.kata`, caches e `node_modules`.
- Leitura de todos os `.kata/*.yaml` exceto `config.yaml`, com PyYAML;
  YAML inválido foi contado e ignorado.
- `surgical.files` foi contado como lista, aceitando dicts e strings.
- O replay usa `kata.replay.load_records` e `summarize` com as mesmas
  políticas da v1: `policy-v1`, `always-agile`, `always-full` e `by-size`.

**Comparações:** roadmap de 2026-12-10 (2.508 tasks), replay v1 (2.524 tasks)
e calibração v1. A diferença de 16 tasks entre o roadmap e o replay são as
tasks P0/P1/P2 criadas depois do roadmap; a diferença de 2 entre o replay e
agora são a task de release e esta análise.

---

## 3. Projetos

### 3.1 Comparação geral

| Métrica | Roadmap | Agora | Δ |
|---|---:|---:|---:|
| Projetos de primeiro nível | 51 | 51 | 0 |
| Com `.kata/` e tarefas | 40 | 40 | 0 |
| Com `.kata/config.yaml` | 27 | 27 | 0 |
| Declaram `typecheck` | 4 | 4 | 0 |
| Linhas de produção | — | 916.602 | — |
| Arquivos de produção | — | 3.948 | — |
| Arquivos de teste | — | 2.235 | — |

O roadmap não publicou os totais de linhas/arquivos; publicou a distribuição
e os exemplos. O total atual serve de linha de base para a próxima medição.

### 3.2 Faixas de projeto

| Faixa | Definição | Roadmap | Agora | Δ |
|---|---|---:|---:|---:|
| **S** | ≤5 mil linhas e ≤30 arquivos | 13 | 13 | 0 |
| **M** | ≤20 mil linhas e ≤100 arquivos | 24 | 24 | 0 |
| **L** | ≤60 mil linhas e ≤250 arquivos | 9 | 9 | 0 |
| **XL** | >60 mil linhas ou >250 arquivos | 5 | 5 | 0 |

A distribuição é idêntica. Os projetos que mais mudaram de tamanho:

| Projeto | Roadmap | Agora | Leitura |
|---|---:|---:|---|
| `kata` | 11,2k / 65 | 13,5k / 72 | cresceu com o próprio backlog P0/P1/P2; continua M |
| `koen` | 76,5k / 284 | 79,0k / 284 | continua XL |
| `seiryu` | 186k / 393 | 186,2k / 395 | estável dentro do arredondamento |
| `dogu-sh` | 43k / 119 | 43,0k / 120 | estável |
| `matsuri` | 46,4k / 260 | 46,4k / 260 | estável |
| `ami` | 45k / 271 | 45,0k / 271 | estável |

Nenhum projeto cruzou um limiar. O crescimento do `kata` é o mais explicável:
o backlog adicionou `sizing.py`, `profile.py`, `replay.py`, testes e docs de
release, mas o projeto permaneceu na faixa M.

### 3.3 Configuração e verificação

| Item | Roadmap | Agora |
|---|---:|---:|
| Com `.kata/config.yaml` | 27 | 27 |
| Sem `.kata/config.yaml` | 24 | 24 |
| Gate 70 | 18 | 18 |
| Gate 90 | 4 | 4 |
| Gate 60 | 1 | 1 |
| Gate 80 | 1 | 1 |
| Gate 85 | 1 | 1 |
| Gate 0 | 1 | 1 |
| Com config, sem gate | 1 | 1 |
| Declaram `typecheck` | 4 | 4 |

A distribuição de gates é a mesma. O número bruto de “sem gate” no JSON é
25 porque ele conta os 24 projetos sem config mais 1 com config sem gate;
a tabela acima separa os dois casos.

**Recorte novo — capacidade de verificação:**

| Capacidade | Projetos | Leitura |
|---|---:|---|
| `full` | 24 | lint + teste + coverage declarados |
| `partial` | 20 | alguns papéis declarados, ou testes sem config completa |
| `observational` | 2 | verificação por observação/smoke, sem suíte no formato usual |
| `none` | 5 | sem stack/testes detectáveis |

O roadmap já dizia que capacidade de verificação não acompanha tamanho; o
recorte confirma: há projetos M com `full` e projetos S com `none` ou
`observational`. Stacks: Python 35, TypeScript 20, JavaScript 9, Rust 7,
Go 1 (projetos multi-stack contam em mais de uma linha).

---

## 4. Tarefas

### 4.1 Total e arquivos cirúrgicos

| Métrica | Roadmap | Agora | Δ |
|---|---:|---:|---:|
| Tarefas válidas | 2.508 | 2.526 | +18 |
| Sem esta análise | 2.508 | 2.525 | +17 |
| YAML ilegível | 37 | 37 | 0 |

O delta de +17 (sem esta análise) é exatamente o backlog P0/P1/P2 (16 tasks)
mais a task de release. Esta análise é a 18ª; o número 2.526 é o total do
snapshot.

| Arquivos | Roadmap | Agora | Δ |
|---|---:|---:|---:|
| 0 | 394 | 394 | 0 |
| 1 | 223 | 223 | 0 |
| 2–3 | 579 | 580 | +1 |
| 4–10 | 931 | 938 | +7 |
| 11+ | 381 | 391 | +10 |
| **Total** | **2.508** | **2.526** | **+18** |

- mediana: **4** (igual);
- p75: **7** (igual);
- p90: **13** (igual);
- p99: **29 → 31**;
- máximo: **115** (igual).

As tasks novas se concentram em 4–10 e 11+ arquivos, o que explica o p99
maior. O bucket 0 não cresceu porque a task de release saiu de 0 para 6
arquivos e esta análise entrou com 0; os dois efeitos se anulam.

### 4.2 Trivialidade e migração

| Item | Roadmap | Agora | Δ |
|---|---:|---:|---:|
| `fit.trivial: true` | 82 | 81 | -1 |
| Dessas, >1 arquivo | 47 | 46 | -1 |
| Dessas, 4–10 arquivos | 10 | 9 | -1 |
| `trivial_kind: borda` | 0 | 46 | +46 |
| `trivial_kind` vazio (lido como `strict`) | 82 | 35 | -47 |

A migração de 2026-12-10 aplicou a regra do P0-2:

- **46 tasks** com 2–5 arquivos e `reason` não vazio receberam
  `trivial_kind: borda`;
- **1 task** (`ami/venv-rebuild`, 8 arquivos) foi marcada `trivial: false`
  para revisão;
- **35 tasks** com 0–1 arquivo continuam sem `trivial_kind` e são lidas como
  `strict`.

O número de tasks triviais “de borda” agora é explícito; antes, 46 delas
eram indistinguíveis de uma alegação estrita. O caso de 8 arquivos era o
único acima do limite C-S e ficou fora da trivialidade, como a regra manda.

### 4.3 Rotas e ciclos

| Rota | Roadmap | Agora | Δ |
|---|---:|---:|---:|
| `code-loop` | 2.085 | 2.102 | +17 |
| `plan-first` | 214 | 214 | 0 |
| `question` | 127 | 127 | 0 |
| `research` | 62 | 63 | +1 |
| `inference` | 2 | 2 | 0 |
| vazio | 18 | 18 | 0 |

O +17 de `code-loop` são as 16 tasks do backlog e a task de release. O +1 de
`research` é esta análise; sem ela, `research` continua 62. Nenhuma task nova
usou `plan-first`, `question` ou `inference`.

| Ciclo registrado | Roadmap | Agora |
|---|---:|---:|
| vazio | 2.508 | 2.507 |
| `full` | 0 | 16 |
| `agile` | 0 | 1 |
| `research` | 0 | 2 |

O campo `fit.cycle` agora existe em **19 tasks** (0,75%): 16 `full`
(15 do backlog + release), 1 `agile` (P2-4, documentação) e 2 `research`
(roadmap + esta análise). As 2.507 tasks restantes continuam sem o campo.
É a primeira vez que o histórico distingue o ciclo curto do completo — mas
só nas tasks novas.

### 4.4 Status e campos novos

| Status | Roadmap | Agora | Δ |
|---|---:|---:|---:|
| `approved` | 2.279 | 2.297 | +18 |
| `think-complete` | 111 | 111 | 0 |
| `draft` | 83 | 83 | 0 |
| `rejected` | 29 | 29 | 0 |
| outros | 6 | 6 | 0 |

O `approved` subiu 18: 16 tasks do backlog, a release e o roadmap (que estava
`think-complete` no roadmap e foi aprovado depois). O `think-complete`
ficou igual porque o roadmap saiu e esta análise entrou.

| Campo novo | Tasks com valor | % de 2.526 |
|---|---:|---:|
| `fit.cycle` | 19 | 0,75% |
| `fit.recommended_cycle` | 19 | 0,75% |
| `fit.phase_set` não vazio | 5 | 0,20% |
| `fit.change.files` / `lines` | 11 | 0,44% |
| `route_policy_version` | 18 | 0,71% |
| `kata_version` (qualquer) | 474 | 18,8% |
| `fit.task_profile.kind` | 2 | 0,08% |
| `fit.quality_bar` | 5 | 0,20% |
| `fit.verification_depth` | 5 | 0,20% |

O schema novo está sendo preenchido, mas a adoção é parcial mesmo entre as
19 tasks novas: 11 têm `fit.change` medido, 5 têm `phase_set` não vazio e
apenas 2 têm `task_profile.kind`. No histórico, os campos faltam em 2.507
tasks (`cycle`), 2.515 (`change`) e 2.508 (`route_policy_version`). Esta
análise entra nessa conta com `change` de 3 arquivos, porque o snapshot foi
refeito depois da verificação dela mesma.

`fit.skipped` (145) e `think.skipped` (187) não mudaram; `hand_back: true`
continua em 2 tasks. O viés não interativo do histórico permanece.

---

## 5. Replay

| Política | Tasks | Concordância | Perdidos | Falsos | Aprovadas |
|---|---:|---:|---:|---:|---:|
| `policy-v1` | 1.744 → 1.745 | 541 → **543** | 2 → **2** | 1.039 → **1.039** | 1.641 → 1.643 |
| `always-agile` | 2.121 → 2.122 | 1 → 1 | 4 → 4 | 1.921 → 1.924 | 2.017 → 2.019 |
| `always-full` | 2.121 → 2.122 | 2.038 → **2.040** | 4 → 4 | 0 → 0 | 2.017 → 2.019 |
| `by-size` | 2.121 → 2.122 | 911 → **914** | 1 → 1 | 1.062 → 1.062 | 2.017 → 2.019 |

O replay leu 2.526 tasks (eram 2.524): +1 task de release comparável e +1
task de análise não comparável (`research`). As mudanças são pequenas:

- `policy-v1` ganhou 2 concordâncias e 1 task comparável; os 1.039 falsos
  candidatos e os 2 escalonamentos perdidos não mudaram;
- `always-full` ganhou 2 concordâncias — o retrato do viés para o ciclo
  completo;
- `by-size` ganhou 3 concordâncias, mas continua com 1.062 falsos candidatos;
- `phase_units` saiu de 0,00 para 0,01 porque 5 tasks têm `phase_set` não
  vazio (19 têm o campo, 14 vazio); ainda não é uma medida de custo útil.

A conclusão da [`calibracao-routing-v1.md`](calibracao-routing-v1.md)
permanece: **não automatizar ainda**. O histórico continua dominado por
`full`, não tem linhas reais nem duração, tem 37 YAMLs ilegíveis e não
permite contrafactual.

---

## 6. O que mudou e por quê

| Mudança | Explicação |
|---|---|
| +18 tasks | 16 tasks P0/P1/P2 + 1 release + esta análise; o roadmap saiu de `think-complete` para `approved` |
| 82 → 81 triviais | a migração marcou `ami/venv-rebuild` (8 arquivos) como `trivial: false` |
| 0 → 46 `borda` | a migração tornou explícitas as tasks de 2–5 arquivos com justificativa |
| 0 → 19 `fit.cycle` | as tasks novas gravam o ciclo; as antigas não tinham o campo |
| 0 → 5 `fit.phase_set` | P2-4, P2-5, release, roadmap e esta análise preencheram os fragmentos |
| +17 `code-loop` | 16 tasks do backlog + release |
| +1 `research` | esta análise; sem ela, a rota continua 62 |
| `kata` 11,2k → 13,5k linhas | o próprio backlog adicionou código, testes e docs; continua M |
| Replay quase estável | o histórico antigo domina; as tasks novas são poucas e majoritariamente `full` |

---

## 7. O que não mudou

- 51 projetos, 13 S / 24 M / 9 L / 5 XL, 27 configs, 4 `typecheck` e a mesma
  distribuição de gates.
- 37 YAMLs ilegíveis (principalmente em `kai` e `genkibot`).
- 145 `fit.skipped` e 187 `think.skipped`; o modo não interativo continua
  sendo parte relevante do histórico.
- 2 `hand_back: true`.
- 18 rotas vazias e 29 tasks rejeitadas.
- A ausência de linhas reais, duração, tokens e contrafactual no histórico.
- A conclusão do replay: nenhuma automação.

---

## 8. Limitações

- **Esta análise conta a si mesma.** Para comparar com o roadmap, use 2.525
  tasks (2.526 menos esta task).
- **`surgical.files` é autodeclarado.** Uma task com 0 arquivos pode ser
  documentação, pesquisa ou fase não preenchida; o bucket 0 não é “mudança
  vazia”.
- **Sem duração/tokens.** `verify.attempts` é o único custo; a média de 0,83
  do replay é tentativas por task comparável, não tempo.
- **`project_profile` lê arquivos rastreados e o conteúdo atual.** Arquivos
  novos ainda não rastreados não entram; a comparação com o roadmap usa a
  mesma base `git ls-files`, mas não é uma precisão de release.
- **37 YAMLs ilegíveis** foram ignorados, não corrigidos. Eles podem conter
  tasks que mudariam a distribuição.
- **`fit.change` só existe em 11 tasks.** A task de release foi corrigida à
  mão depois que o `--verify-task` re-mediu a árvore limpa e gravou `0/T`;
  não trate os 11 valores como amostra representativa.
- **As faixas são limiares.** Um projeto a 1 arquivo ou 1 linha do limite
  pode mudar de faixa sem mudança real de risco.

---

## 9. Recomendação

1. **Manter `policy-v1` como recomendação**, nunca como troca automática de
   skill.
2. **Corrigir o re-medimento do `--verify-task`** para usar a janela
   `base..HEAD` (ou `base..approved_commit`), não o diff da árvore. Sem isso,
   `fit.change` e `recommended_cycle` podem ser sobrescritos em tarefas já
   commitadas e o `--audit` produz falso `sobredimensionamento`.
3. **Coletar linhas reais e custo** nas tasks novas: `fit.change.lines`,
   duração, comandos e tentativas. O replay atual não consegue comparar
   custo.
4. **Preencher os campos novos de forma consistente** em toda task nova:
   `fit.cycle`, `fit.phase_set`, `fit.change`, `fit.task_profile`,
   `fit.quality_bar` e `fit.verification_depth`.
5. **Rodar uma amostra controlada de tasks S com `kata-agile`** e comparar
   com tasks S semelhantes que rodaram no ciclo completo. Só depois decidir
   sobre automação.
6. **Repetir esta análise** após o próximo lote; o script é reproduzível e o
   JSON é o snapshot.

---

## 10. Reprodução

```bash
PYTHONPATH=src python3 scripts/analyze_projects.py \
  --root "$HOME/dev/ninja-apps" \
  --json docs/analise-projetos-2026-12.json \
  --markdown /tmp/opencode/analise-projetos-raw.md

PYTHONPATH=src python3 scripts/replay_routing.py \
  --root "$HOME/dev/ninja-apps" \
  --output /tmp/opencode/replay-atual.md \
  --json-output /tmp/opencode/replay-atual.json
```

O `--markdown` do analisador é a tabela bruta; este relatório é a leitura
comparativa. O JSON é o snapshot dos 51 projetos e das 2.526 tasks.
