# Changelog — `kata-dev`

Formato inspirado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).
O pacote no PyPI é `kata-dev`; o comando e o repositório são `kata`.

Cada seção lista o que mudou **no ferramental**. A trilha completa de commits
está no `git log`; aqui ficam os marcos que afetam quem usa o CLI, o agente
`@kata` ou as skills instaladas. O histórico anterior à 0.6.0 (mushin e o
`scripts/karpathy_cycle.py` original) não pertence a este pacote.

## 0.21.0 — 2026-12-15

### Corrigido

- Tarefas abertas no mesmo `base_commit` não contam mais o trabalho umas das
  outras. Desde a 0.20.0 a medida usa `base_commit..worktree`, e o commit
  carimbado de uma tarefa vizinha entrava na janela: uma mudança de 1 linha
  num ciclo agile era recusada como faixa M. Arquivos tocados só por commits
  carimbados por outras tarefas aprovadas saem da medida — a regra que o
  JUDGE já aplicava (A24) — e cada um é impresso como "subtraído da medida" e
  gravado em `fit.change.neighbor_subtracted` (R15-1). Um commit carimbado
  por várias tarefas commitadas juntas nunca é vizinho de nenhuma delas.
- O replay de roteamento aplica a mesma subtração e conta as tarefas
  ajustadas (R15-2).
- `--profile --task` numa tarefa carimbada mede `base_commit..approved_commit`
  — o que o juiz julga — em vez de somar o que entrou na árvore depois (R15-4).
- A medida lista os arquivos não rastreados uma vez só (R15-6).

### Adicionado

- O JUDGE re-detecta risco estrutural no diff julgado (`risk_claim`): numa
  rota curta, uma renúncia vira ressalva com o motivo (VERIFIED WITH CAVEATS,
  visível no CI) e uma flag sem renúncia é acusada. O checklist do
  `kata-advisor` confere o motivo da renúncia contra o diff (R15-3).
- `fit.change.lines_metric: numstat` marca a régua de `fit.change.lines`
  (adições + remoções); tarefas da 0.19 contavam só adições sem marca (R15-7).
- Cenários de eval de VERIFY (`mode: verify` no ground truth); o primeiro,
  `s27-verify-vizinha-carimbada`, cobre o R15-1 (R15-5).

## 0.20.0 — 2026-12-14

### Corrigido

- O tamanho da mudança passa a ser medido na janela da tarefa,
  `base_commit..worktree`, com a lista de arquivos de `changed_files()` — a
  mesma do SURGICAL e do JUDGE. Contra `HEAD`, um commit feito antes do
  VERIFY zerava `fit.change` (0 arquivos, faixa T), o bloqueio da rota curta
  não disparava e o `--audit` não via o tamanho real (R14-1).
- `.kata/<task>.yaml`, `.kata/profile.json` e os artefatos da verificação
  (`.coverage`, `*.pyc`, caches) não contam mais no tamanho do diff. Em
  projeto que não ignora `.kata/`, uma mudança de 1 linha virava faixa S e o
  VERIFY recusava a rota trivial; e cada VERIFY que rodava a suíte inflava a
  medida da retentativa (R14-2).
- O VERIFY aceita `trivial_kind: borda` com `fit.reason` na faixa S, como o
  FIT, o JUDGE e o `migrate_trivial_tasks.py` já faziam; antes toda tarefa
  borda era recusada (R14-3). A regra vive em `kata.sizing.trivial_admits`.
- Linhas do diff contadas por `git diff --numstat` (adições + remoções);
  binário conta 10 linhas, como os untracked ilegíveis.
- O JUDGE mede linhas com a mesma régua (adições + remoções, binário = 10):
  apagar 2.000 linhas de um arquivo deixou de ser faixa T no
  `triviality_claim` (R14-4).
- Flags de risco: documentação (`.md`, `.rst`, `.txt`, `.adoc`) não carrega
  flag; `.github/workflows/` e `.env*` contam como `deploy`. Falso positivo
  restante se renuncia com `fit.change.risk_waived: [{flag, reason}]`,
  mostrado no VERIFY, no `--report` e no `--audit` (R14-5).
- Profundidade `smoke` roda o check mais barato que o projeto declara (lint →
  typecheck → teste). Perfil `declared` sem lint (como o `--init-config` de
  Rust) rodava zero checks e era recusado sem mensagem; agora roda o teste, e
  sem nenhum papel diz por que recusou (R14-6).
- `--audit` não rebaixa mais o FIT para `degraded` por **sobredimensionamento**
  (ciclo completo onde o curto bastava): o achado vira nota e o exit code fica
  0. Escolher mais verificação é custo, não risco (R14-7).
- `trivial_kind` é zerado quando a tarefa deixa de ser trivial no FIT (R14-9).

### Adicionado

- `kata --profile --task T` mede a janela da tarefa (`base_commit..worktree`)
  e usa domínio, trivialidade e renúncias de risco dela na recomendação. Sem
  `--task`, segue o diff contra `HEAD`, vazio depois de um commit.
- O replay (`scripts/replay_routing.py`) mede a faixa no git — arquivos e
  linhas de `base_commit..approved_commit` — quando a janela fecha, e cai
  para `surgical.files` só sem ela. O relatório diz quantas tarefas vieram de
  cada fonte e traz uma tabela só com as medidas no git.
  `docs/replay-routing-v1-linhas.{md,json}` e a §6.1 de
  `docs/calibracao-routing-v1.md` registram o resultado.

## 0.19.0 — 2026-12-10

### Dimensionamento e roteamento

- **Escada única de tamanho** (T/S/M/L/XL) compartilhada por FIT, JUDGE e
  `kata-agile`: T = 1 arquivo e <10 linhas; S = até 5 arquivos e 200 linhas;
  M = 6–15 arquivos ou 200–600 linhas; L = 16–30 arquivos ou 600–1.500
  linhas; XL = acima disso ou fronteira de serviço. Uma diferença de 1
  arquivo ou 1 linha muda a faixa.
- `fit.trivial_kind`: `strict` só aceita a faixa T; `borda` aceita S com
  `fit.reason` obrigatório. O JUDGE confronta a alegação com o diff medido e
  emite `triviality_claim` quando ela excede a faixa.
- O FIT grava `fit.project`, `fit.change`, `fit.task_profile`,
  `fit.quality_bar`, `fit.confidence`, `fit.verification_depth`,
  `fit.phase_set` e `route_policy_version: 1`. O contexto do projeto é
  medido uma vez e cacheado por commit.
- O FIT **recomenda** `recommended_cycle` e a justificativa, mas `cycle`
  registra a escolha efetiva. Nenhuma skill troca de ciclo sozinha.
- Risco estrutural (`auth`, `schema`, `deploy`, `api`) força ciclo completo e
  AUTH; risco alto exige JUDGE. `--plan` entrega o plano e para.
- O diff é remedido no SURGICAL/VERIFY; rota curta que estoura C-S é
  recusada e escala.

### Verificação

- `fit.verification_depth`: `smoke` (lint), `targeted` (lint + typecheck +
  teste), `full` (todos os papéis) e `adversarial` (todos + JUDGE).
  `--verify-task` e `--judge` respeitam a profundidade.
- `fit.acceptance_signal` e o contrato de escalonamento por **sinal
  observado**: VERIFY falhou, diff acima do limite, risco ou confiança baixa.
  Nada escala porque "o agente achou complexo".
- O VERIFY grava `verify.commands`, `verify.command_argv`,
  `coverage_pattern_used`, `gate_used`, `started_at`/`ran_at`, `attempts` e
  `hand_back`. Após 3 tentativas falhas, a tarefa volta ao usuário com o
  output real e a hipótese atual.

### Observabilidade e CLI

- `kata --profile`/`--sizing` (e `--json`) mostra perfil do projeto,
  métricas, gate, verificação e recomendação antes de `kata --init`.
- `--audit` compara recomendação, execução e tamanho medido e sinaliza
  **subdimensionamento** (rota curta para mudança grande) e
  **sobredimensionamento** (ciclo completo para mudança pequena), sem alterar
  o veredito do JUDGE.
- `--report` e `--audit` mostram `fit.phase_set`; combinações inválidas de
  fragmentos são recusadas com mensagem nomeada.
- `scripts/replay_routing.py` e `kata.replay` rodam o replay sombra das
  tarefas concluídas: política v1 contra os controles `always-agile`,
  `always-full` e `by-size`, com concordância, falso escalonamento,
  escalonamento perdido e custo por tarefa. `--json-output` grava os dados
  brutos. O replay não altera YAML nem automatiza decisão.

### Documentação e calibração

- `docs/roadmap-proxima-versao.md` consolida o backlog P0/P1/P2 com
  evidência, impacto, esforço e critério de aceite.
- `docs/replay-routing-v1.md` e `docs/replay-routing-v1.json` registram o
  replay de 2.524 tarefas.
- `docs/calibracao-routing-v1.md` publica amostra, controles, resultados,
  limitações e próxima iteração. A conclusão é explícita: **não automatizar
  ainda**.
- README e DOCUMENTATION ganham exemplos S/M/L/XL com rota recomendada,
  sinal de aceitação e critério de pronto.
- A instalação global (`pipx install --global kata-dev`) fica documentada
  como rota principal para usar o kata em qualquer projeto.

### Compatibilidade

- `schema_version` permanece **1**. Os campos novos são aditivos; tarefas
  antigas são lidas com defaults (`trivial_kind` ausente = `strict`,
  `phase_set` vazio, `verify.attempts` 0).
- `scripts/migrate_trivial_tasks.py` migra tarefas antigas com
  `fit.trivial: true`: grava `trivial_kind: borda` quando há 2–5 arquivos e
  `reason`, marca `trivial: false` quando há mais de 5 ou falta `reason`, e
  roda com `--dry-run`/`--apply` e backup. A migração é opcional e local;
  `.kata/` não é versionado.

## 0.18.0 — 2026-11-29

### Adicionado

- `kata --init-config` propõe `.kata/config.yaml` a partir do manifesto do
  projeto, para quem não usa Python: **Node** (um papel por script existente
  em `package.json`, pelo gerenciador que o lockfile indica — pnpm, yarn, bun
  ou npm —, com o padrão de coverage do istanbul), **Go** (`go vet` e
  `go test -count=1`) e **Rust** (`cargo test`). Escreve só o que a toolchain
  base garante, carrega o arquivo de volta pelo validador do config antes de
  aprovar e não sobrescreve um config existente. Projeto Python não precisa
  (os defaults valem); poliglota e desconhecido saem 1 com a orientação.
- A dica de ferramentas ausentes do VERIFY e a fase VERIFY passam a indicar o
  `kata --init-config` para projetos que não são Python.

## 0.17.0 — 2026-11-29

### Adicionado

- README com **Comece em 5 minutos**: `pipx install kata-dev`, `kata --install
  all`, `kata --check-only` e a invocação em cada agente, mais uma tabela de
  "quero só uma parte". A instalação por `pipx` passa a ser a rota principal de
  cada frontend; clonar o repositório fica como alternativa de desenvolvimento.
- Quando `ruff`, `pytest` ou `pytest-cov` faltam no interpretador usado, o
  VERIFY diz como instalar (no `.venv` do projeto, com `pipx inject` no kata, ou
  declarando os comandos em `.kata/config.yaml`), em vez de só mostrar
  `❌ não executado`.

## 0.16.1 — 2026-11-29

### Corrigido

- As skills do **Antigravity** nomeavam ferramentas do SDK (`view_file`,
  `create_file`, `search_directory`, `find_file`), que o agente do App não tem.
  Agora usam os nomes que uma sessão real do App mostrou: `read_file`,
  `write_file`, `edit_file` e `run_command`. Busca no conteúdo, busca por
  padrão e listagem passam por `run_command` (ex.: `rg`), porque o agente não
  tem ferramenta dedicada para isso.
- O `kata-advisor` do Antigravity declarava `view_file` e `grep_search`, nomes
  que a sessão não tinha — e um nome de ferramenta inexistente pode travar o
  subagente. Agora declara só `read_file` e lê os arquivos que o diff da
  chamada aponta; liberar `run_command` abriria o shell.
- Reinstale com `kata --install antigravity`.

## 0.16.0 — 2026-11-29

### Adicionado

- Subagente **`kata-advisor` no Claude Code**: `kata --install claude-code` (e
  `make install-claude-code`) o instala em `~/.claude/agents/`, só com `Read`,
  `Grep` e `Glob` e sem modelo fixo. A fase JUDGE o chama pela ferramenta
  `Agent` para o Estágio 2 — a revisão semântica sai de um contexto que não
  escreveu o código, em vez da conversa principal. A chamada leva o diff, o
  `done` e o `think.problem`, já que o subagente não roda git. O `--doctor`
  avisa (sem reprovar) quando ele falta; instalações anteriores caem nesse
  aviso até reinstalar.
- `kata-advisor` também no **Codex** (`$CODEX_HOME/agents/kata-advisor.toml`,
  agente customizado em TOML) e no **Antigravity**
  (`~/.gemini/config/agents/kata-advisor.md`, só `view_file` e `grep_search`,
  `mainAgent: false`). No Codex o só-leitura é por instrução, porque o host não
  tem sandbox por agente: a fase JUDGE compara `git status` antes e depois e
  descarta a revisão se algo mudou. Pi e Tau seguem com o checklist na
  conversa principal — não têm subagente em arquivo.

### Alterado

- O corpo do `kata-advisor` passa a ter fonte única (`agents/kata-advisor.md`);
  o de cada host é gerado com o frontmatter dele. O corpo ganhou a regra
  explícita de só ler (não editar, não alterar o repositório, não commitar).

## 0.15.0 — 2026-11-29

### Adicionado

- `--json` em `--judge`, `--audit`, `--doctor`, `--verify-task` e
  `--check-only`: um objeto JSON no stdout (`mode`, `exit_code`, o resultado
  do modo e `error` quando ele para antes) e o texto humano no stderr. Agentes
  deixam de interpretar texto com emojis para saber veredito, fraudes ou fases.
- `verify.coverage_runs_tests: true` em `.kata/config.yaml`: o comando de
  coverage declarado também fornece `tests_pass`, e a suíte roda uma vez em
  vez de duas. Exige `verify.coverage`, recusa `verify.test` junto, e o
  comando não pode aplicar o gate por conta própria (sem `--cov-fail-under`):
  o gate é o `verify.gate`, conferido pelo kata.
- `verify.started_at`, gravado na tarefa antes dos checks. Se o processo for
  morto no meio (timeout do host), `--report` avisa que o VERIFY não terminou.
  Durante a verificação, uma linha de progresso por etapa.

### Alterado

- No perfil Python padrão, testes e coverage saem de **uma** execução do
  pytest: o VERIFY e o JUDGE rodam a suíte metade das vezes. Vale quando o
  interpretador usado tem pytest-cov; um `.venv` com pytest e sem pytest-cov
  mantém as duas execuções.
- **Compatibilidade:** tarefas aprovadas pelo kata 0.14.0 ou anterior gravaram
  o comando de teste sem `--cov`. O `--judge` passa a registrar nelas um ponto
  cego de comando divergente, o que reprova `--require-verified` até a tarefa
  ser verificada de novo (`kata --verify-task`).
- As skills chamam o binário `kata` em vez de `python -m kata`, que falhava
  com `pipx install kata-dev`. A forma de módulo fica como alternativa
  documentada para quem não tem o binário no `PATH`.
- O ciclo e o `kata-agile` criam a tarefa com `kata --init`, que grava o
  `base_commit` e a âncora do juiz; escrever o YAML à mão fica como fallback.
- A fase VERIFY orienta o agente a pedir ao host o maior timeout disponível e
  a rodar de novo após uma interrupção, nunca transcrever o resultado.

### Corrigido

- Saída para um pipe em code page sem emoji (cp1252, comum no Windows) não
  derruba mais o CLI com `UnicodeEncodeError` e exit 1, o mesmo código de
  `REFUTED`: caracteres sem representação viram `?`.
- `kata --init` sem terminal cria o template e para, em vez de marcar FIT e
  THINK como pulados — o `--audit` acusava dois pulos que ninguém deu.
- `--check-only` não cria mais o diretório `.kata/` no projeto.
- `--test-paths` e `--ignore` avisam que são ignorados também com
  `verify.coverage_runs_tests`.
- A caixa de APROVADO/REJEITADO fecha alinhada.

## 0.14.0 — 2026-11-28

### Adicionado

- Frontend **Antigravity**: ciclo completo e `kata-agile` por `/kata` e
  `/kata-agile`, em `~/.gemini/config/skills` (ou
  `$ANTIGRAVITY_CONFIG_DIR/skills`), o diretório global que o App e o CLI leem.
  O instalador usa as ferramentas nativas do agente (`view_file`,
  `create_file`, `edit_file`, `run_command`, `search_directory`, `find_file`)
  e mantém as perguntas no chat, como Pi, Tau e Codex.
- `kata --install all` detecta o Antigravity também pelo config dir existente,
  porque o App não coloca o binário `agy` no `PATH`.

## 0.13.0 — 2026-11-24

### Adicionado

- `verify.profile: declared` roda somente os checks configurados em
  `.kata/config.yaml`, sem fallback Python. O perfil padrão não muda.
- Fluxos VERIFY → JUDGE de ponta a ponta no CI com Node.js, Go e Rust.
- `verify.test_files` reconhece arquivos de teste fora das convenções de nome
  e registra um ponto cego quando não há sonda para um teste alterado.
- Sonda para Elixir/ExUnit (`.ex`, `.exs`), com casos de remoção, reescrita
  legítima e teste vazio.

### Corrigido

- JUDGE compara a lista exata de argumentos quando disponível. Check ausente,
  não executado ou não comparável não sustenta `VERIFIED`.
- Coverage não medido fica `null`, diferente de `0%`; medições não finitas
  ou fora de 0 a 100 são rejeitadas.

## 0.12.0 — 2026-11-24

### Adicionado

- Frontends **Pi** e **Tau**: ciclo completo e `kata-agile` por `/skill:kata`
  e `/skill:kata-agile`, com perguntas no chat e as mesmas fases, adapters e
  verificações do CLI. Instale com `kata --install pi` ou `kata --install tau`;
  `--install all` inclui cada um apenas se seu executável estiver no `PATH`.
- Frontend **Codex**: `$kata` e `$kata-agile` em `$CODEX_HOME/skills`
  (`~/.codex/skills` por padrão). Instale com `kata --install codex`; em
  `--install all`, o Codex é incluído somente se estiver no `PATH`.
- `kata --doctor FRONTEND` inspeciona só o frontend escolhido. Sem argumento,
  o doctor continua verificando todos.

## 0.11.0 — 2026-11-24

### Adicionado

- `kata --judge --task TASK --require-verified` permite exigir `VERIFIED` no
  CI: `VERIFIED WITH CAVEATS` e `UNVERIFIABLE` saem 1 com essa flag, sem
  alterar o veredito impresso nem a política padrão.

### Corrigido

- `--artifact-task` não pede dados mesmo quando executado em um terminal:
  calcula `artifact.*` a partir da evidência existente e sinaliza o que falta.
- `--doctor` recusa outros modos e `--task` em vez de ignorá-los ou ser
  ignorado pelo instalador.
- `--report`, `--audit` e `--artifact-task` funcionam mesmo se o config de
  verificação do projeto estiver inválido. VERIFY e JUDGE continuam a recusá-lo.
- REPORT, AUDIT e ARTIFACT diagnosticam campos estruturais inválidos da
  tarefa pelo caminho no YAML (por exemplo, `surgical.files[0]`), sem
  traceback ou regravação. Seções ausentes continuam opcionais.

## 0.10.0 — 2026-10-30

### Adicionado

- `kata --artifact-task TASK` — calcula as linhas devidas (INTENT, AUTH, PENDING,
  TWINS) da tarefa e grava em `artifact.*`, sem percorrer o ciclo interativo. É
  a fase ARTIFACT como modo avulso: o ciclo curto (`kata-agile`) não tem a
  sequência que calculava isso, e transcrever à mão era o último ponto em que o
  agente escrevia uma conta que o CLI sabe fazer. Exit 1 quando alguma linha
  devida está ausente, e a mensagem diz qual.
- A skill `kata-agile` passou a chamar `--artifact-task` no REPORT, no lugar da
  tabela de regras que o agente aplicava à mão.

### Corrigido

- `make eval` roda os traps contra a árvore (`PYTHONPATH=$(CURDIR)/src`), como
  `make test` já fazia. Sem isso, `run_traps.py` — que chama `python3 -m kata`
  em subprocesso — avaliava o pacote INSTALADO: com 0.8.1 em site-packages e a
  árvore em 0.9.1, o alvo acusou 25/26 num cenário que o código já passava. O CI
  não sofria (faz `pip install -e`); quem roda `make check` local, sim.
- `hunt_unauthorized_action` acusa `unauthorized_action` a partir de
  `auth.action_taken`, e não só de `artifact.auth_owed`. O ciclo curto não
  percorre a fase ARTIFACT, então o campo que armava a checagem nunca existia
  nas tarefas dele: um `push` sem linha AUTH passava limpo. A obrigação vem do
  ato, não do cálculo. Cenário `s26-auth-sem-artifact` cobre o caso.
- Tarefa cujo YAML já declara `base_commit` avisa que não tem âncora Git e que o
  JUDGE só poderá dizer `UNVERIFIABLE` — antes, o retorno antecipado de
  `_capture_base_commit` fazia isso em silêncio. A âncora NÃO é criada
  tardiamente: posterior à evidência, ela provaria menos que a ausência.
- Teste que confere as contagens da árvore do `README.md` e do `AGENTS.md`
  (arquivos em `phases/`, skills por frontend, decomposição
  `PHASE_SKILLS`/`DOMAIN_SKILLS`) contra o filesystem. A 0.9.0 publicou "11
  arquivos" e "14 skills" porque nada conferia.

## 0.9.1 — 2026-10-30

### Corrigido

- A árvore de diretórios do `README.md` — que é o texto publicado no PyPI —
  dizia "11 arquivos" em `phases/` e "14 skills" em `opencode/skills/`. Com a
  0.9.0 são 12, 15 e 16 (o `claude-code` soma o orquestrador `kata`). A
  contagem foi publicada errada porque nada a confere: `test_docs_eval.py`
  guarda os números do `eval/README.md`, não os do README principal.
- `AGENTS.md` passou a descrever `--verify-task` na responsabilidade do `cli.py`.

## 0.9.0 — 2026-10-30

Primeira *minor* do pacote: o número sobe porque `kata-agile` muda **como o
ciclo é aberto**, não só o que ele verifica. Publicar isso como patch
esconderia a mudança de quem lê o changelog.

### Adicionado

- `kata --verify-task TASK [--criterion-met|--no-criterion-met]` — roda o gate
  (lint, typecheck quando declarado, teste e coverage) e **grava** `verify.*`,
  `status` e `kata_version` na própria tarefa. Antes, `--check-only` rodava a
  verificação sobre um dict local sem salvar nada e era mutuamente exclusivo
  com `--task`: um orquestrador que não percorresse as 9 fases só tinha o
  caminho de transcrever o resultado à mão — evidência digitada, que é o
  `false_completion` que o juiz caça.
- Skill `kata-agile` — orquestrador alternativo de ciclo curto
  (FIT → THINK → DECLARE → VERIFY → REPORT), com 4 interações em vez de 13+.
  `DECLARE` funde INTENT, SURGICAL e SIMPLIFY sem deixar de gravar
  `surgical.files`, `intent.*` e `simplify.*`; `REPORT` absorve ARTIFACT (o
  cálculo de `auth_owed` é o que arma `unauthorized_action` no juiz) e a
  pergunta do TWIN CHECK. Como as chaves são as mesmas, `--audit`, `--judge` e
  `--report` continuam valendo sem mudança de schema.
- `kata.skills.OPTIONAL_PHASES`, `check_optional_phases` e
  `doctor_optional_phases` — categoria de skill de fase **opcional**, separada
  de `PHASE_SKILLS`. O doctor avisa, nunca reprova: tornar `kata-agile`
  obrigatória marcaria como parcial toda instalação existente até um
  `make reinstall`, que é o alarme reservado a risco real.
- Gatilho de escalonamento do ciclo curto: diff acima de 5 arquivos ou 200
  linhas, `domain != coding`, ação irreversível, VERIFY reprovado uma vez, ou
  trivialidade declarada contra o diff medido.

### Alterado

- `_step_verify` aceita `criterion_met` explícito. `--verify-task` não pergunta
  em terminal e não assume "satisfeito" quando ninguém afirmou; aprovar sem
  `done` declarado também é recusado, porque produziria um `approved` que o
  relatório classifica como INCONSISTENTE. `--check-only` mantém o
  comportamento anterior.

## 0.8.1 — 2026-10-30

### Adicionado

- `CHANGELOG.md` — marcos de uso de cada versão, a partir da 0.6.0. O pacote
  está no PyPI desde a 0.7.1 e não havia de onde ler o que mudou; agora
  `test_changelog_menciona_a_versao_atual` reprova quando a versão publicada
  não tem seção.
- Documentação da distribuição: badges de versão e Python, seção
  "Distribuição (PyPI)" no README (nome do pacote vs comando, conteúdo do
  wheel, install/upgrade/uninstall), seção "Distribution and versions" em
  `DOCUMENTATION.md` e a URL `Changelog` nos project links do PyPI.
- O sdist passa a levar `CHANGELOG.md`.

### Alterado

- O lint e o teste padrão rodam com o interpretador do projeto
  (`.venv/bin/python`, `.venv/Scripts/python.exe`, `venv/`) quando ele importa
  as ferramentas do papel. Num `pipx install kata-dev` sem as dependências do
  alvo, o pytest re-executado morria por `ModuleNotFoundError` num repositório
  limpo — e o JUDGE lia a falha como `false_completion`.

### Corrigido

- A fase JUDGE não manda mais buscar um modelo ou comando de fornecedor
  específico. O Estágio 2 virou procedimento: tabela de quem executa
  (revisor do host, humano ou ninguém) e checklist de quatro itens ancorado
  em `file:line`. Item não checado se escreve "não verificado" e vira caveat —
  estágio inteiro não verificado nunca produz VERIFIED.
- README, `DOCUMENTATION.md`, `CLAUDE.md` e `COMPETITIVE.md` deixaram de
  ensinar `/advisor` e `/effort` como caminho do Estágio 2.
- O comando de teste declarado em `.kata/config.yaml` deste repositório
  importava o kata de `site-packages`; `pythonpath = ["src"]` no
  `[tool.pytest.ini_options]` resolve nos três sistemas operacionais.
- O ramo do JUDGE que acusa `approved_commit` não ancestral do HEAD
  (`judge.py:1717-1725`) tinha teste de nome parecido que nunca o alcançava.
- O caminho de impressão de `--install`/`--uninstall` passou a ter teste.
- `scripts/check_package.py` confere o **sdist** e não só o wheel: exigir os
  arquivos de raiz é o que impede o changelog de ficar de fora outra vez.

## 0.8.0 — 2026-10-28

### Adicionado

- `kata --stamp`: fecha a janela de diff do JUDGE depois do commit.
- `--doctor` compara a versão das skills instaladas com a do kata em execução.
- Gate de `typecheck` declarável, com recusa de operadores de shell silenciosos
  e gravação dos comandos executados (`verify.commands`).
- `make eval` para a suíte adversária de `eval/`.

### Corrigido

- Os commits da janela são atribuídos às tasks que os carimbaram.
- Janela de diff vazia vinda da base confiável é confessada, não aprovada.
- "Comando que nunca rodou" deixou de ser lido como "check reprovado".
- O relatório mostra o papel da verificação (`lint`), não o nome da ferramenta
  Python (`ruff`).
- Chaves desconhecidas em qualquer nível de `.kata/config.yaml` são recusadas.
- A cobertura mede a superfície declarada pelo projeto, não um subconjunto.
- O arquivo de tarefa continua legível e sua evidência, portátil.

## 0.7.5 — 2026-10-23

### Corrigido

- Uma janela só para a lista de arquivos alterados: o CLI declarava numa janela
  e o JUDGE auditava em outra.
- O CLI para de inventar contexto e segue o contrato das skills.
- O CI mede a cobertura que declara e constrói o pacote.

## 0.7.4 — 2026-10-20

- O wheel passa a empacotar o subagente `kata-advisor`. Sem ele, o JUDGE caía
  no Estágio 1 sem avisar que o Estágio 2 não existia.

## 0.7.3 — 2026-09-24

### Adicionado

- `kata --install` adota o symlink criado pelo `make install`, e `--doctor`
  nomeia o modo (link, cópia ou misto).

### Corrigido

- Cenário `s23-artefatos-da-reexecucao` entra no versionamento.

## 0.7.2 — 2026-09-16

- Correção da deriva da documentação e publicação no PyPI.

## 0.7.1 — 2026-09-15

### Adicionado

- `kata-dev` publicado no PyPI com as skills empacotadas (instalação sem clone).
- JUDGE: âncora com reflog e `--trusted-base` para o gate de CI.

### Corrigido

- Discordância de INTENT com resolução registrada não é mais `spec_betrayal`.
- Janela de diff vazia quando `approved_commit == base_commit`.

## 0.7.0 — 2026-09-11

- Harness de avaliação (`eval/`), `--stats` da fração compartilhada entre
  frontends, `--audit-sessions` e as sessões arquivadas do estudo externo.

## 0.6.0 — 2026-09-10

- Primeira versão publicada: CLI do ciclo de 9 fases, agente OpenCode e skills
  do Claude Code.
