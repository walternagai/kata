# Kata (型) — Agent Instructions

> Python 3.11+ | CLI + OpenCode, Claude Code, Pi, Tau, Codex e Antigravity | Karpathy Development Cycle + Fable Method

## O que é este repo

Kata é a ferramenta que implementa o ciclo FIT → THINK → SIMPLIFY → INTENT → SURGICAL → VERIFY → TWIN CHECK → ARTIFACT → REPORT, com AUDIT e JUDGE adversarial.
Este repositório contém o **código da ferramenta** (CLI, agente OpenCode e
skills para Claude Code, Pi, Tau, Codex e Antigravity), não um projeto onde o kata é aplicado.

A referência técnica detalhada está em [`DOCUMENTATION.md`](DOCUMENTATION.md).

O ciclo é inspirado em duas fontes complementares:

1. **Karpathy Development Cycle** (Andrej Karpathy): pensar antes de codar,
   manter o código mínimo, mudanças cirúrgicas, verificação objetiva.
2. **The Fable Method** (Sahir619/fable-method): classificar a tarefa antes de
   agir (fit gate), triviality gate, evidência antes de ação, verificação
   adversarial, relatório outcome-first. O fit gate e o modo `--plan` do kata
   são adaptações diretas dos gates do fable-method.
   Repositório: https://github.com/Sahir619/fable-method

## Arquitetura

```
src/kata/       código Python (cli.py, config.py, install.py, fit.py, verify.py,
                judge.py, report.py, skills.py, __init__.py, __main__.py —
                e assets/, o gerado que viaja no wheel)
tests/          testes pytest (test_cli.py, test_config.py, test_fit.py,
                test_verify.py, test_judge.py, test_skills.py,
                test_domains.py, test_install.py — roda os instaladores .sh
                de verdade; test_install_bundled.py — o --install do wheel;
                test_eval_harness.py — parser de fraudes do
                run_traps.py; test_skills_build.py — gerados vs. phases/ fonte
                única; test_schema_contract.py — schema documentado no
                DOCUMENTATION.md contra o código e o template do --init)
opencode/       definição do agente, subagente e skills para o OpenCode
  agent/kata.md          prompt do agente orquestrador @kata
  agents/kata-advisor.md subagente de revisão adversarial semântica (Hostile Reviewer),
                         gerado de agents/kata-advisor.md
  skills/kata-*/SKILL.md 15 skills (10 de fase + 4 domain adapters + o
                         orquestrador alternativo kata-agile; TWIN CHECK
                         vive no orquestrador)
claude-code/    skills para o Claude Code
  skills/kata/SKILL.md   orquestrador (papel equivalente ao agente @kata)
  skills/kata-*/SKILL.md as mesmas 15 skills (mesmo procedimento,
                         nomes de ferramenta do host — não são texto idêntico)
pi/ e tau/      orquestrador e skills para Pi e Tau (`/skill:kata`)
codex/          orquestrador e skills para Codex (`$kata`)
antigravity/    orquestrador e skills para Antigravity (`/kata`)
domains/        adapters de domínio opcionais, fonte única como phases/
                (TEMPLATE.md documenta o schema; kata-devops.md,
                kata-data-analysis.md, kata-research.md e kata-docs.md são os
                adapters — gerados como skills e opcionais no --doctor)
eval/           cenários de trap adversarial (python3 eval/run_traps.py)
scripts/check_package.py          confere o wheel publicado contra src/kata/assets/
scripts/install.sh                instala via symlinks em ~/.config/opencode/
scripts/install-claude-code.sh    instala via symlinks em ~/.claude/
CHANGELOG.md      marcos de uso de cada versão publicada (o README é a página do PyPI)
DOCUMENTATION.md  referência técnica; RELEASING.md é o processo de publicação
```

Os seis frontends compartilham o mesmo backend Python: só a camada de
orquestração/interação muda. Lint, teste, coverage e o judge sempre rodam
pelo pacote `kata` — e os comandos de cada papel saem de `.kata/config.yaml`
do projeto alvo, com os defaults Python (ruff/pytest/pytest-cov) valendo
para o que não for declarado.

Claude Code, Pi, Tau, Codex e Antigravity são integrações por skills. Claude
Code, Codex e Antigravity têm também o subagente revisor `kata-advisor`
(`<frontend>/agents/`, em TOML no Codex), chamado pela fase JUDGE; Pi e Tau não
têm subagente em arquivo e rodam o Estágio 2 do JUDGE na conversa principal.
Pi, Tau, Codex e Antigravity carregam as fases pelo índice de skills e aguardam
no chat.

**A fonte de uma fase é uma só: `phases/kata-<fase>.md`.** Os arquivos em
`opencode/`, `claude-code/`, `pi/`, `tau/`, `codex/` e `antigravity/` são **gerados** por
`scripts/build_skills.py` —
não os edite à mão; `make build-skills` os regrava e
`tests/test_skills_build.py` reprova se ficarem desatualizados.

O subagente `kata-advisor` não é fase nem domínio: o corpo vive em
`agents/kata-advisor.md`, e cada host com a capacidade `subagent_reviewer`
declara o próprio frontmatter (`advisor` em `FRONTENDS`, no
`scripts/build_skills.py`). O build gera `<frontend>/agents/` para OpenCode,
Claude Code, Antigravity (markdown) e Codex (TOML, corpo em
`developer_instructions`) e os espelha em `src/kata/assets/` — sem o espelho o
wheel sairia com uma fase JUDGE que manda chamar um subagente que o wheel não
traz. Edite `agents/kata-advisor.md`; os gerados e o espelho, não.

Antes disto a fase vivia em duplicata mantida por disciplina manual, e a
disciplina falhou: 395 linhas divergentes, parte delas melhoria aplicada num
frontend e esquecida no outro. Na comparação histórica OpenCode/Claude Code,
93,1% das linhas são compartilhadas (`python3 scripts/build_skills.py --stats`);
o restante é diferença declarada, não acidental.

Na fonte, o que muda por frontend se escreve de três formas:

- `{{RUN}}`, `{{READ}}`, `{{ASK}}`, `{{LOAD_PHASE}}`… — como o host chama
  cada **papel** de `REQUIRED_ROLES`. São papéis, não nomes de ferramenta:
  `RUN` é "executar um comando", não "bash". Variável não declarada é erro
  de build, nunca texto literal.
- `<!--if:closed_choice_ask-->` / `<!--ifnot:...-->` — bloco que depende de uma
  **capacidade** do host. É a forma preferida: quase todo conteúdo condicional
  deste repositório existe porque a ferramenta de perguntar é de escolha
  fechada, e não porque o frontend se chama Claude Code.
- `<!--only:opencode-->` — bloco por **identidade**. Só para o que de fato é
  identidade: frontmatter, título, prefixo de invocação. Escrever um bloco de
  capacidade como `only:` obriga um terceiro host com a mesma forma a ser
  adicionado a cada bloco à mão — a duplicata voltando por outra porta.

Cuidado com concordância: `{{ESTE_ORQUESTRADOR}}` e `{{AGENTE_CAP_MIN}}` mudam de
gênero entre os frontends ("O prompt do agente" / "Esta skill"), e o
adjetivo seguinte tem de concordar com os dois. Quando não der, escreva a
frase sem a variável — "o orquestrador" descreve ambos e não flexiona.

Comando do CLI nas fases é sempre o binário `kata` (R13-1): com
`pipx install kata-dev`, `python -m kata` não importa o pacote. A forma de
módulo aparece só como alternativa nomeada, uma vez por skill que roda o CLI;
`test_comandos_das_skills_chamam_o_binario_kata` reprova o resto.

Cuidado com `question`: a **rota** `question` é valor de `fit.route` e se
escreve igual em todos os frontends; só a **forma** de perguntar vira
`{{ASK}}`. Trocar uma pela outra faz o frontend instruir `route:
AskUserQuestion`, que o CLI não reconhece.

Fases com lógica objetiva (FIT, VERIFY, JUDGE) continuam existindo também em
`src/kata/` — mudança de comportamento ali tem de acompanhar a fonte.

- `fit.py` é a lógica do fit gate (diff_stats, is_trivial) modularizada para
  testes independentes.
- `config.py` é a leitura de `.kata/config.yaml` (`load_verify_config`, `load_advisor_config`)
  para comandos do projeto e diretrizes do advisor (modelo/effort/skip_trivial).
- `verify.py` é a lógica de verificação (ruff/pytest/coverage) modularizada
  para testes independentes. No perfil Python padrão, teste e coverage saem de
  uma execução só do pytest, sem `--cov-fail-under` (o gate é conferido na
  linha `TOTAL`), quando o interpretador tem pytest-cov (R13-3). Abriga as
  consultas ao git compartilhadas: `untracked_files` e `changed_files` (janela
  `base..approved_commit`, com os filtros de escrituração do kata e de artefato
  de ferramenta). O CLI e o JUDGE leem a mesma lista — antes eram duas
  implementações, e uma tarefa retomada depois do commit era declarada numa
  janela e auditada em outra (revisão completa 2026-10, B5).
- `judge.py` é a lógica adversarial que verifica fraudes e inconsistências (Estágio 1 do JUDGE).
- `skills.py` é o preflight: a lista canônica de skills que o ciclo precisa e
  a checagem de instalação por frontend (`kata --doctor`). Instalação parcial
  reprova; ausente não. Uma fase rodada sem a skill dela vai para
  `preflight.skills_missing` e o `--audit` a gradua como `degraded`.
  `OPTIONAL_PHASES` é a terceira categoria: skills geradas e instaladas (hoje
  só `kata-agile`, o orquestrador de ciclo curto) que o doctor **avisa** e não
  exige — quem roda o ciclo completo não perde nada sem elas, e exigi-las
  marcaria toda instalação existente como parcial.
- `install.py` é o `kata --install` / `--uninstall` / `--force`: copia as
  skills empacotadas de `src/kata/assets/` para o config dir do frontend, sem
  exigir clone do repo (quem instalou via `pipx install kata-dev` não tem
  checkout). No OpenCode copia também o agente orquestrador (`agent/kata.md`);
  em todo host de `Frontend.subagentes` (OpenCode, Claude Code, Codex,
  Antigravity), o subagente em `agents/` (`.toml` no Codex). A recusa do advisor é reportada mas
  não interrompe o resto (sem ele o JUDGE cai no Estágio 1, que continua
  válido), enquanto a recusa do orquestrador interrompe. A prova de "criado
  pelo Kata" é o marcador `.kata-managed`, que guarda versão e hashes do que
  foi instalado: conteúdo intacto é upgrade seguro; drift do usuário é
  recusado no install e preservado no uninstall, ou vai para `.bak` com
  `--force`. `kata --install` (Python) e `scripts/install.ps1` (PowerShell)
  são caminhos separados, com registros de posse próprios; desinstale pelo
  mesmo caminho que instalou.
- O CLI (`cli.py`) orquestra as 9 fases + audit + judge opcional e chama
  `fit.py`, `verify.py`, `judge.py`; o I/O de relatório/auditoria
  (`_step_report`, `_print_judge_verdict`, `_audit_task`, `_print_doctor`) vive
  em `report.py` (S7-refactor) e é re-exportado pelo `cli` para os testes.
  `--verify-task` é o gate avulso de uma tarefa: roda o mesmo `_step_verify` e
  grava a evidência no YAML, que é o que um ciclo curto precisa — `--check-only`
  não salva nada e não combina com `--task`. As combinações de modos são
  validadas por tabela em `_valida_combinacoes()` (`_MODOS_DE_ACAO`,
  `_ACEITAM_TASK`, `_SO_COM`, R13-7): modo novo é uma entrada na tabela, não
  mais uma linha em seis `if`. `--json` (R13-6) passa por `_executa_com_json()`
  e cada modo acrescenta o seu resultado com `_registra_json()`.
- Entry point do CLI: `kata.cli:main` (declarado em `pyproject.toml`).

## Desenvolvimento

```bash
make build-skills  # gera opencode/, claude-code/, pi/, tau/, codex/ e antigravity/ a partir de phases/
make check-skills  # falha se o gerado estiver desatualizado
make test      # pytest + coverage (gate 70%)
make package   # constrói o wheel/sdist e confere o conteúdo contra src/kata/assets/
make lint      # ruff check src/ tests/ eval/ scripts/
make format    # ruff format src/ tests/ eval/ scripts/
make format-check  # ruff format --check — o lint não vê drift de formatação

make install                 # symlinks do agente + skills em ~/.config/opencode/
make uninstall               # remove os symlinks
make install-claude-code     # symlinks das skills em ~/.claude/
make uninstall-claude-code   # remove os symlinks
```

Rodar um único teste: `python3 -m pytest tests/test_verify.py::TestRunRuff -v`

Release: [`RELEASING.md`](RELEASING.md) — bump nos dois arquivos, seção da
versão em [`CHANGELOG.md`](CHANGELOG.md) (um teste reprova sem ela), `make package`,
tag anotada, `twine` (não `uv publish`) e a verificação de sha256 em venv limpo.

Ordem recomendada: `make lint && make test` (e `make format-check` antes de
commitar — o CI reprova drift de formatação que o `ruff check` não vê).

`.github/workflows/ci.yml` roda `make lint`, `make format-check`,
`make check-skills`, `make test`, `python3 eval/run_traps.py` e `make package`
(o wheel é construído e conferido contra `src/kata/assets/`; sem esse job, um
`package-data` quebrado só aparecia no dia do release), em Python
3.11 e 3.12, a cada push na `main` e em todo PR. O CI chama o Makefile de
propósito: o que é verificado local e o que é verificado remoto não devem
poder divergir.

## Instalação — symlinks, não cópias

`scripts/install.sh` cria **symlinks** de `opencode/` para `~/.config/opencode/`;
`scripts/install-claude-code.sh` faz o mesmo de `claude-code/skills/` para
`~/.claude/skills/`. Isso significa que rodar `make build-skills` reflete
imediatamente na instalação, sem reinstalar. Use `make reinstall` /
`make reinstall-claude-code` só se criar **novos** arquivos de skill/agent.

Para quem **não** tem o checkout (instalado via `pipx install kata-dev`), o
mesmo efeito vem de `kata --install opencode|claude-code|pi|tau|codex|antigravity|all`, que **copia** o
gerado embarcado em `src/kata/assets/` — sem symlink e sem repo. O `--doctor`
diagnostica os dois casos (e nomeia o modo: link, cópia ou misto); `--uninstall`
remove só o que o `--install` criou.

Os dois modos convivem: `kata --install` **adota** o symlink que o instalador
shell criou — se o alvo tem o mesmo conteúdo do asset, o link vira cópia sem
`--force` e sem `.bak`. Link para skill editada no checkout não é adotado (é do
dev, não nosso) e o doctor mostra esse estado como misto, com quais skills são
link e quais são cópia. Um `.bak` de symlink nosso, deixado por `--force` de
versão antiga, é removido pelo `--uninstall`; `.bak` de conteúdo do usuário
nunca é.

Ambos respeitam `OPENCODE_CONFIG_DIR` / `CLAUDE_CONFIG_DIR` quando definidos.
Há instaladores PowerShell equivalentes (`scripts/*.ps1`) com `-Copy` para
ambientes sem symlink e `-Uninstall`.

## Cobertura de testes

- `pyproject.toml` omite só `__main__.py` — **`cli.py` é medido**.
- Gate: `fail_under = 70`. Cobertura atual: alta (ver `make test` para número exato).
- Testes mockam `kata.verify._run` (wrapper de subprocess) — ruff e pytest
  reais nunca são invocados pela suíte.
- Exceção deliberada: as classes que exercitam o JUDGE contra o git
  (`TestJudgeTaskDetectsCommittedFraud`, `TestJudgeSeesUntrackedFiles`) criam
  um repositório real em `tmp_path` e chamam `git` de verdade. Cegueira a
  commit/untracked não é reproduzível com mock — o mock é justamente o que
  esconderia o defeito.
- `test_schema_contract.py` lê o `DOCUMENTATION.md` e cobra que o schema
  documentado cubra o que o código lê/grava e o template do `--init`. Mudar
  qualquer um dos três sem sincronizar os outros quebra a suíte.
- Fixtures de eval (`eval/scenarios/*/fixture`) são projetos deliberadamente
  quebrados e ficam fora do ruff (`extend-exclude` no `pyproject.toml`) — o
  s03 planta um F401 de propósito. Não "consertar" nem lintá-los.

## Convenções de código

- `from __future__ import annotations` no topo de todo módulo.
- Docstrings e comentários em **Português (BR)**. Código (identificadores) em inglês.
- Type hints em todas as funções.
- Imports: stdlib → third-party → local (alfabético por grupo).
- `snake_case` funções/variáveis, `PascalCase` classes.
- Sem `print()` em código de biblioteca — só em CLI output direto. Logging via
  `logging` ou `rich.console.Console`.
- Ruff: `line-length=100`, `target-version=py311`, regras `E/F/W/I/UP/B`.

## Compatibilidade com mushin

mushin é um agente local anterior ao kata, de repositório privado do autor —
não faz parte deste pacote, não é distribuído com ele, e não existe em lugar
nenhum deste checkout. A única relação é de schema: `.kata/<task>.yaml` é
compatível com o `.karpathy/` que o mushin usava, então migrar é
`ln -s .karpathy .kata`. No repositório privado do mushin (não neste), o
`scripts/karpathy_cycle.py` original não foi removido — continua lá como
fallback headless daquele agente, sem relação com o código deste pacote.
