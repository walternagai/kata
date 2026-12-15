# Calibração do roteamento — política v1

**Status:** relatório de pesquisa, não decisão de automação.

**Fonte:** replay sombra sobre as tarefas de `~/dev/ninja-apps`, gerado por
[`scripts/replay_routing.py`](../scripts/replay_routing.py). Dados brutos em
[`replay-routing-v1.json`](replay-routing-v1.json); leitura por tarefa em
[`replay-routing-v1.md`](replay-routing-v1.md).

**Reprodução:**

```bash
PYTHONPATH=src python3 scripts/replay_routing.py \
  --root "$HOME/dev/ninja-apps" \
  --output docs/replay-routing-v1.md \
  --json-output docs/replay-routing-v1.json
```

---

## 1. Pergunta

A política v1 de dimensionamento — faixa da mudança, contexto do projeto,
risco e capacidade de verificação — escolhe a rota certa com frequência
suficiente para justificar automação?

A resposta deste relatório é **ainda não**. O replay mostra que a política é
útil como recomendação, mas o histórico não permite provar que as rotas mais
curtas teriam o mesmo resultado. Antes de automatizar, faltam linhas de diff,
duração/custo e um conjunto de tarefas com desfecho comparável.

---

## 2. Política v1

A recomendação combina:

| Sinal | Uso |
|---|---|
| `fit.change.band` | T/S/M/L/XL pelo diff medido |
| `fit.project.profile` | S/M/L/XL pelo contexto do projeto |
| `fit.change.risk_flags` | auth/schema/deploy/API forçam o ciclo completo |
| `fit.verification` | `none`/`observational` pedem `plan-first` |
| `fit.task_profile` | tipo, novidade, acoplamento e criticidade |
| `fit.recommended_cycle` | recomendação; `fit.cycle` continua sendo a escolha |

Regras principais:

- risco estrutural → `full`;
- verificação sem sinal objetivo → `plan-first`;
- C-XL, ou C-L em projeto L/XL → `plan-first`;
- C-M → `full`;
- C-S → `agile`;
- C-T → `trivial`, salvo projeto XL ou gate trivial recusado.

A recomendação **não troca a skill**. O usuário escolhe; a divergência fica
registrada para o `--audit`.

---

## 3. Amostra

| Métrica | Valor |
|---|---:|
| Tarefas lidas | 2.524 |
| Projetos com tarefas | 40 |
| Aprovadas | 2.294 (90,9%) |
| Tarefas com YAML ilegível | 37 |
| Faixa inferida T | 708 |
| Faixa inferida S | 974 |
| Faixa inferida M | 664 |
| Faixa inferida L | 151 |
| Faixa inferida XL | 27 |

Rotas observadas:

| Rota | Tarefas |
|---|---:|
| `full` | 2.038 |
| `plan-first` | 214 |
| `question` | 125 |
| `trivial` | 82 |
| `research` | 62 |
| `inference` | 2 |
| `agile` | 1 |

O viés é evidente: o histórico foi produzido quase todo no ciclo completo;
`kata-agile` aparece **uma vez**. Isso não significa que o ciclo completo era
necessário — significa que não há amostra de rotas curtas para comparar.

---

## 4. Resultados

| Política | Tarefas comparáveis | Concordância | Política mais longa | Política mais curta | Escalonamento perdido | Falso escalonamento | Aprovadas | Tentativas/tarefa |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `policy-v1` | 1.744 | 541 | 63 | 1.140 | 2 | 1.039 | 1.641 | 0,83 |
| `always-agile` | 2.121 | 1 | 82 | 2.038 | 4 | 1.921 | 2.017 | 0,85 |
| `always-full` | 2.121 | 2.038 | 83 | 0 | 4 | 0 | 2.017 | 0,85 |
| `by-size` | 2.121 | 911 | 47 | 1.163 | 1 | 1.062 | 2.017 | 0,85 |

Definições:

- **Concordância:** a política escolheria a mesma rota que foi usada.
- **Política mais longa:** ela exigiria mais rigor que a rota observada.
- **Política mais curta:** ela aceitaria menos rigor que a rota observada.
- **Escalonamento perdido:** política mais longa + rota observada que falhou.
  É candidato, não prova: o histórico não sabe se a rota longa teria passado.
- **Falso escalonamento:** política mais curta + rota observada aprovada.
  É custo potencial, não prova de que a rota curta teria o mesmo resultado.

O número de `fases/tarefa` não aparece porque as tarefas históricas não têm
`fit.phase_set`; o replay o registra como 0. O custo disponível é
`verify.attempts` (média 0,83–0,85), que mede tentativas de verificação, não
tempo, tokens ou interações.

---

## 5. Leitura

1. **A política v1 é conservadora em relação ao observado?** Não: ela
   recomenda rota mais curta em 1.140 tarefas comparáveis. Se metade dessas
   tarefas falhasse na rota curta, o custo de retrabalho cresceria — e o
   histórico não permite saber.
2. **O ciclo completo foi over-processing?** Em 2.038 tarefas a rota foi
   `full`; muitas tinham faixa S/T. O `always-full` tem 2.038 concordâncias,
   mas isso é o retrato do viés, não uma prova de necessidade.
3. **O `by-size` é melhor?** Tem 911 concordâncias e 1 escalonamento perdido,
   mas ainda 1.062 falsos candidatos. Sem custo, não há como preferi-lo.
4. **Qual o risco de automatizar agora?** Alto: o replay não tem
   contrafactual, as linhas de diff não estão no YAML e 37 tarefas nem são
   legíveis. Uma automação seria uma aposta com evidência parcial.

---

## 6. Limitações

- **Faixa por arquivos, não por linhas.** `surgical.files` é autodeclarado;
  não há linhas de diff no histórico. Uma tarefa de 1 arquivo/300 linhas pode
  aparecer como T.
- **Sem duração/tokens.** `verify.attempts` é o único custo disponível;
  `phase_set` está vazio nas tarefas antigas.
- **Sem contrafactual.** O desfecho observado é condicional à rota usada.
- **Viés de seleção.** O histórico é dominado por `code-loop`/`full`; rotas
  curtas quase não foram usadas.
- **37 YAMLs ilegíveis.** Principalmente em `kai`/`genkibot`; foram ignorados,
  não corrigidos.
- **Política v1 é heurística.** Ela não foi treinada; os controles também são
  regras fixas.

---

## 6.1 Replay com linhas reais (2026-12)

O replay passou a medir a faixa no git quando a janela
`base_commit..approved_commit` fecha (arquivos + linhas, a régua do FIT, sem
`.kata/` nem artefatos de ferramenta); sem ela, mantém o `surgical.files`.
Resultado em [`replay-routing-v1-linhas.md`](replay-routing-v1-linhas.md) /
[`.json`](replay-routing-v1-linhas.json):

Primeira rodada (2026-12-14, ainda sem subtrair vizinhas; os arquivos
linkados foram regerados com a subtração — ver a ressalva abaixo):

- 2.546 tarefas lidas; **1.055 medidas no git**, 1.491 por `surgical.files`.
- Todas as tarefas, `policy-v1` (v1: 2.524 tarefas; agora 2.546): concordância 541 → **695**, falso
  escalonamento 1.039 → **750**, escalonamento perdido 2 → 2. O ganho vem de
  tarefas de 1–5 arquivos com centenas de linhas que antes caíam em T/S.
- Só as medidas no git (603 comparáveis para `policy-v1`): concordância
  **389 (64,5%)**, falso escalonamento **185 (30,7%)**, perdido **2**.
  `by-size` empata com a `policy-v1` nesse recorte (185 falsos, 2 perdidos):
  o perfil do projeto ainda não separa as duas.

**Ressalva de medição (corrigida em R15-2):** das 1.072 tarefas com janela,
**487 compartilham o `base_commit`** com outra tarefa do mesmo projeto; a
janela delas incluía os commits das vizinhas e superestimava a faixa. O
replay agora subtrai os arquivos tocados só por commits carimbados por
vizinhas aprovadas — a regra A24 do juiz, a mesma do FIT/VERIFY desde o
R15-1. Tarefas commitadas juntas carimbam o mesmo commit (285 no acervo, em
13 projetos); esse commit nunca é vizinho de quem o carimbou nem da tarefa
cuja janela ele fecha. Regerado em 2026-12-15 (2.552 tarefas; o acervo
cresceu desde a rodada anterior), com a ablação sem subtração no mesmo
acervo:

| `policy-v1` | sem subtração | com subtração |
|---|---:|---:|
| Todas: comparáveis / concordância | 1.610 / 695 | 1.618 / **672** |
| Todas: falso escalonamento / perdido | 751 / 2 | **785** / 2 |
| Só git: comparáveis / concordância | 603 / 389 (64,5%) | 611 / **366 (59,9%)** |
| Só git: falso escalonamento / perdido | 185 / 2 | **219** / 2 |

**134** tarefas medidas no git tiveram arquivos de vizinhas subtraídos. O
viés previsto era para cima, e a correção confirma: com a faixa real, a
`policy-v1` recomenda rota mais curta para mais tarefas que rodaram o ciclo
completo e foram aprovadas — o falso escalonamento sobe de 185 para 219 no
recorte do git, e o escalonamento perdido continua 2. Nada disso prova que a
rota curta teria passado. A conclusão continua **não automatizar**.

## 7. Próxima iteração

1. ~~Coletar linhas reais~~ — feito para tarefas carimbadas (§6.1), com a
   janela de tarefas que compartilham `base_commit` separada pelos carimbos
   (R15-2). Vizinha sem carimbo continua contando.
2. **Coletar custo** por tarefa: duração, interações, comandos e tokens
   quando disponíveis. `verify.attempts` sozinho não mede custo.
3. **Replay com desfecho comparável:** selecionar tarefas com `phase_set`,
   `verify.commands` e `judge` preenchidos; rodar a política em sombra.
4. **Amostra de rotas curtas:** usar `kata-agile` em tarefas S reais e
   comparar com tarefas S semelhantes que rodaram no ciclo completo.
5. **Só então automatizar:** e apenas se o ganho de custo não vier com
   escalonamento perdido acima do aceitável.

A política v1 permanece como **recomendação** e o `kata-agile` continua
explicitamente escolhido. O relatório é insumo para a próxima versão, não
autorização para mudar o roteamento.
