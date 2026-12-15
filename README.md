# Kata (型)

[![CI](https://github.com/walternagai/kata/actions/workflows/ci.yml/badge.svg)](https://github.com/walternagai/kata/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/kata-dev?label=PyPI)](https://pypi.org/project/kata-dev/)
[![Python](https://img.shields.io/pypi/pyversions/kata-dev)](https://pypi.org/project/kata-dev/)

> Python 3.11+ | CLI + OpenCode, Claude Code, Pi, Tau, Codex e Antigravity | Karpathy Development Cycle + Fable Method

Kata (型, "forma/padrão") é um CLI Python, um agente OpenCode e um conjunto
de skills para Claude Code, Pi, Tau, Codex e Antigravity que implementam o ciclo
FIT → THINK → SIMPLIFY → INTENT → SURGICAL → VERIFY → TWIN CHECK → ARTIFACT → REPORT,
com AUDIT e JUDGE adversarial, inspirado em:

1. **Karpathy Development Cycle** (Andrej Karpathy): pensar antes de codar,
   manter o código mínimo, mudanças cirúrgicas e verificação objetiva.
2. **The Fable Method** (Sahir619/fable-method): classificar a tarefa antes de
   agir (fit gate), triviality gate, evidência antes de ação, verificação
   adversarial e relatório outcome-first.

Para a referência técnica completa, consulte [`DOCUMENTATION.md`](DOCUMENTATION.md).

## Comece em 5 minutos

Nada para clonar. Você precisa de Python 3.11+ e do
[`pipx`](https://pipx.pypa.io) para a instalação global.

**Requisito principal e básico: o `kata` precisa estar no PATH global do
sistema.** Não basta instalar em `~/.local/bin` ou no `.venv` de um projeto:
as skills chamam `kata` por nome, e apps GUI (Antigravity, OpenCode, Claude
Code) e sandboxes de terminal não herdam o PATH do seu shell. A instalação
global é o que faz o CLI funcionar em todos os repositórios e projetos.

**1. Instale o CLI globalmente e as skills**

```bash
# pipx ≥ 1.5
sudo pipx install --global kata-dev

# pipx < 1.5 (ex.: Ubuntu 24.04): use os diretórios globais explícitos
sudo env PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin \
  pipx install kata-dev

command -v kata             # confira qual binário o shell resolve
/usr/local/bin/kata --version   # confirma o binário global
/usr/local/bin/kata --install all   # instala nos frontends desta máquina
/usr/local/bin/kata --doctor        # confere: "Instalação completa"
```

Se você tem outro `kata` antes no PATH (um `.venv` ativado, por exemplo), o
`command -v` mostra esse; o binário global continua em `/usr/local/bin/kata`.
Para os agentes, é o global que importa.

Se `sudo pipx --version` mostrar uma versão anterior à 1.5, use a segunda
forma do bloco (ou o caminho completo do seu pipx).

Em projeto aberto por SSH/remote, repita a instalação global **no host
remoto**: é lá que o agente executa os comandos. No Windows, o `--global` do
pipx não é suportado; use `pipx install kata-dev`, `pipx ensurepath` e
confirme com `where kata` — para apps GUI, adicione
`%USERPROFILE%\.local\bin` ao PATH do sistema ou use o caminho absoluto do
binário.

**2. Rode o gate num projeto Python** (na raiz dele, com `tests/`):

```bash
kata --check-only      # ruff + pytest + coverage ≥ 70%, sem perguntas
```

Se faltar `ruff`, `pytest` ou `pytest-cov`, o próprio kata diz como instalar
— no `.venv` do projeto ou no kata (`sudo pipx inject --global kata-dev ruff
pytest pytest-cov`; em pipx < 1.5, use a forma com `PIPX_HOME`/`PIPX_BIN_DIR`
da seção de instalação).

Projeto Node, Go ou Rust? Gere o config antes:

```bash
kata --init-config     # lê package.json / go.mod / Cargo.toml e escreve .kata/config.yaml
kata --check-only
```

Revise o arquivo gerado; para outras stacks, veja
[Projetos que não são Python](#projetos-que-não-são-python).

**3. Use no seu agente**: `/kata` no Claude Code e no Antigravity, `@kata` no
OpenCode, `$kata` no Codex, `/skill:kata` no Pi e no Tau. O ciclo pergunta o
que for preciso e grava cada fase em `.kata/<tarefa>.yaml`.

Não precisa adotar tudo de uma vez — cada peça funciona sozinha:

| Quero… | Comando |
|---|---|
| um gate de qualidade no CI | `kata --check-only` (com `--json` para ler o resultado num script) |
| conferir se o agente fez o que disse numa tarefa concluída | `kata --task <nome> --judge --require-verified` |
| ver o perfil do projeto e a rota sugerida antes de começar | `kata --profile` |
| o ciclo completo, guiado pelo agente | `/kata`, `@kata`, `$kata` ou `/skill:kata` |
| um ciclo curto para tarefa pequena | `/kata-agile` (e equivalentes) |

O ciclo completo:
```
FIT → THINK → SIMPLIFY → INTENT → SURGICAL → VERIFY → TWIN CHECK → ARTIFACT → REPORT
                                                                           ↓ (opcional)
                                                                         JUDGE
```

Modos adicionais do CLI: `--audit` (gradua as fases da tarefa como
followed / skipped / faked / degraded e sinaliza sub/sobredimensionamento da
rota) e `--check-only` (só verificação, para CI).

Para tarefa pequena ou média há o **ciclo curto** `kata-agile` (skill opcional),
com cinco fases e quatro interações:

```
FIT → THINK → DECLARE → VERIFY → REPORT
```

Ele encurta a conversa, não a verificação: o gate continua sendo
`kata --verify-task <nome>`, que grava lint/teste/coverage na própria tarefa,
e as chaves gravadas são as mesmas — `--audit`, `--judge` e `--report` seguem
valendo. Tarefa que estoura o gatilho (diff grande, domínio não-`coding`, ação
irreversível) escala para o `@kata` completo.

A régua de tamanho é a mesma no FIT, no `kata-agile` e no JUDGE:

| Faixa | Limite | Rota base |
|---|---|---|
| **T — trivial** | 1 arquivo e <10 linhas, sem comportamento novo nem busca | gate trivial + verificação pontual |
| **S — pequena** | até 5 arquivos e 200 linhas | `kata-agile` |
| **M — média** | 6–15 arquivos ou 200–600 linhas | ciclo completo |
| **L — grande** | 16–30 arquivos ou 600–1.500 linhas | ciclo completo + `--plan` |
| **XL — extra** | mais de 30 arquivos ou 1.500 linhas, ou fronteira de serviço | `--plan` + decomposição |

Diferença de 1 arquivo ou de 1 linha já muda a faixa: os limites são
inclusivos na faixa que começa. Auth, schema/migração, deploy/infra e API
pública **forçam** o ciclo completo, independentemente do diff; com ação
irreversível, AUTH é obrigatório, e risco alto exige `--judge`.

A rota barata roda primeiro e só escala por **sinal observado**: o
`kata --verify-task` falhou, o diff passou do limite, apareceu um promotor
de risco ou o domínio não é `coding`. Não se escala por “o agente achou
complexo”. O FIT grava `acceptance_signal` e `verification_depth`; o
`--audit` marca `degraded` quando uma mudança M/L/XL foi roteada como
trivial/agile.

O FIT também mede o **perfil do projeto** — linhas/arquivos de produção,
testes, stacks, capacidade de verificação e gate — e grava em `fit.project`.
O cálculo exclui vendor, gerados, docs e caches e é cacheado em
`.kata/profile.json` pelo commit do Git.

O **perfil da tarefa** (`fit.task_profile`) registra `kind`, `novelty`,
`coupling` e `criticality`; `fit.quality_bar` e `fit.confidence` completam a
decisão. Bugfix, feature e refactor usam `gate`; docs usam `observational`;
infra/auth/schema usam `gate+judge`; review usa `manual`. Valores fora do
enum são recusados com mensagem nomeada.

O FIT **recomenda** um ciclo (`recommended_cycle` + `recommended_reason`),
mas não troca a skill sozinho: o usuário escolhe, e `cycle` registra a
escolha efetiva. O `--audit` denuncia quando a rota escolhida ficou abaixo da
recomendação.

O diff é **remedido no SURGICAL e no VERIFY**. Se ele crescer para M/L/XL,
o `kata --verify-task` recusa a rota curta e pede o ciclo completo; a decisão
não fica congelada no FIT inicial.

A profundidade da verificação segue `fit.verification_depth`: `smoke` roda
lint; `targeted` roda lint + typecheck + teste; `full` roda tudo; e
`adversarial` exige `--judge` depois da aprovação. Risco estrutural força
`adversarial`.

O `fit.phase_set` registra os fragmentos efetivamente usados (por exemplo,
`fit → think → declare → verify → report` no `kata-agile`). Combinações
inválidas — `declare` com SIMPLIFY/INTENT/SURGICAL, fase fora de ordem ou
`judge` no meio — são recusadas; `--report` e `--audit` mostram as fases.

### Exemplos por faixa

| Faixa | Exemplo | Rota | Sinal de aceitação | Critério de pronto |
|---|---|---|---|---|
| **S** | ajustar dois componentes e o teste correspondente (3 arquivos, ~80 linhas) | [`kata-agile`](DOCUMENTATION.md#the-short-cycle-kata-agile) | `kata --verify-task <task>` | teste do componente e build passam; diff ≤5 arquivos/200 linhas |
| **M** | novo endpoint + validação + testes (8 arquivos, ~250 linhas) | ciclo completo | `kata --verify-task <task>` + `--audit` | gate do projeto e critério `done` satisfeitos |
| **L** | migrar um módulo de 18 arquivos (~900 linhas) | [`--plan`](DOCUMENTATION.md#cli) + ciclo completo | `kata --verify-task <task>` | plano aprovado e gate completo |
| **XL** | trocar autenticação em 35 arquivos/2 serviços (~2.000 linhas) | `--plan` + decomposição | `kata --verify-task <task>` + `--judge` | subtarefas verificadas e veredito do JUDGE |

Os exemplos seguem a matriz de decisão do roadmap: projeto grande, auth,
schema, deploy ou API pública promovem a rota, e o diff real pode ser
remedido no SURGICAL/VERIFY.

Como um kata marcial, é uma sequência disciplinada e repetível de movimentos:
classificar a tarefa, pensar antes de codar, manter o código mínimo, verificar
intenção, mudanças cirúrgicas e verificar com critérios objetivos.

## Instalação

A rota recomendada para qualquer frontend é a do [Comece em 5 minutos](#comece-em-5-minutos):
**instalação global** do CLI (`sudo pipx install --global kata-dev`) e
`kata --install <frontend>`. A instalação global é requisito principal e
básico para o `kata` ser encontrado em todos os repositórios e projetos,
inclusive por agentes GUI e sandboxes. `kata --install` instala as skills e os
agentes no host; o CLI vem da instalação global. As seções abaixo trazem o que
é próprio de cada host e a alternativa por checkout (symlinks para o
repositório, útil para quem desenvolve o kata).

### Agente OpenCode

```bash
# Com o kata já instalado globalmente (Comece em 5 minutos):
kata --install opencode
# Reinicie o OpenCode
```

A partir do checkout (desenvolvimento): `git clone https://github.com/walternagai/kata.git`
e `make install` na raiz do clone.

Após reiniciar, use `@kata` no OpenCode para iniciar o ciclo. O subagente
`kata-advisor` (Hostile Reviewer) é disponibilizado para revisão adversarial semântica.

No Windows PowerShell, use o instalador nativo:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install.ps1
# Para evitar links simbólicos/junctions, use cópias:
# .\scripts\install.ps1 -Copy
# Desinstalar: .\scripts\install.ps1 -Uninstall
```

O instalador usa `OPENCODE_CONFIG_DIR` quando definido; caso contrário, usa
`~/.config/opencode`, o caminho global do OpenCode em todas as plataformas.

> `kata --install` (Python) e `scripts/install.ps1` (PowerShell) são caminhos
> de instalação separados, com registros de posse próprios. Desinstale pelo
> mesmo caminho que instalou; não misture os dois no mesmo config dir.

### Skills Claude Code

```bash
# Com o kata já instalado globalmente (Comece em 5 minutos):
kata --install claude-code
```

A partir do checkout (desenvolvimento): `make install-claude-code` na raiz do clone.

Depois de instalado, use a skill `kata` no Claude Code (ex: `/kata`, ou
descreva a tarefa e deixe o Claude Code acioná-la pela descrição).

No Windows PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install-claude-code.ps1
# Para evitar links simbólicos/junctions, use cópias:
# .\scripts\install-claude-code.ps1 -Copy
# Desinstalar: .\scripts\install-claude-code.ps1 -Uninstall
```

O instalador usa `CLAUDE_CONFIG_DIR` quando definido; caso contrário, usa
`~/.claude`, o caminho global do Claude Code em todas as plataformas.

Diferente do agente `@kata` do OpenCode, o orquestrador no Claude Code é uma
skill: o ciclo do kata é muito interativo — pergunta a cada fase — e isso se
encaixa melhor na conversa principal do que em um subagente isolado que só
reporta um resumo ao final. O único subagente é o revisor: o instalador põe o
`kata-advisor` em `~/.claude/agents/`, só com `Read`, `Grep` e `Glob`, e a fase
JUDGE o chama para o Estágio 2 — sem o contexto de quem implementou, que é o
que tira o viés de autoavaliação.

### Skills Pi e Tau

As seções de Pi, Tau, Codex e Antigravity assumem o `kata` já instalado
globalmente, como no [Comece em 5 minutos](#comece-em-5-minutos).

Com uma versão do CLI Kata que liste `pi` e `tau` em `kata --help`, e com o
harness desejado no `PATH`, instale as skills:

```bash
kata --install pi   # ~/.pi/agent/skills (ou $PI_CODING_AGENT_DIR/skills)
kata --install tau  # ~/.tau/skills
kata --doctor pi    # ou: kata --doctor tau
```

Em uma sessão já aberta, execute `/reload`. Use `/skill:kata` para o ciclo
completo (ex.: `/skill:kata --plan minha-tarefa`) ou `/skill:kata-agile` para
o ciclo curto. As confirmações acontecem no chat. Não é necessário instalar
extensões do Pi ou do Tau. Para remover as skills, use `kata --uninstall pi`
ou `kata --uninstall tau`.

### Skills Codex

```bash
kata --install codex   # ~/.codex/skills (ou $CODEX_HOME/skills)
kata --doctor codex
```

No Codex, selecione a skill em `/skills` ou mencione `$kata` (ex.:
`$kata --plan minha-tarefa`) para o ciclo completo e `$kata-agile` para o
ciclo curto. Se a instalação não aparecer na sessão atual, abra uma nova.
O `--install` também põe o agente customizado `kata-advisor` em
`~/.codex/agents/kata-advisor.toml`, que a fase JUDGE usa no Estágio 2. O
Codex não tem sandbox só leitura por agente: a instrução proíbe editar, e a
fase compara o `git status` antes e depois da revisão.
Para remover as skills gerenciadas, use `kata --uninstall codex`.

### Skills Antigravity

```bash
kata --install antigravity   # ~/.gemini/config/skills (ou $ANTIGRAVITY_CONFIG_DIR/skills)
kata --doctor antigravity
```

O App e o CLI do Google Antigravity leem skills do padrão aberto em
`~/.gemini/config/skills/` (o CLI também lê `~/.gemini/skills/`, mas o App
não). Use `/kata` para o ciclo completo (ex.: `/kata --plan minha-tarefa`) ou
`/kata-agile` para o ciclo curto; o agente também ativa a skill sozinho quando
o pedido casa com a descrição. O App não coloca o binário `agy` no `PATH`, e
por isso `kata --install antigravity` também reconhece o config dir existente.
O sandbox de terminal do App também não herda o PATH do seu shell: a
[instalação global](#comece-em-5-minutos) é o que garante que o agente
encontre `kata`; se o comando ainda for bloqueado, autorize o bypass do
sandbox naquele projeto.
O `--install` também põe o subagente `kata-advisor` em
`~/.gemini/config/agents/` (só `read_file`, `mainAgent: false`,
`model: inherit`), que a fase JUDGE chama por `invoke_subagent` no Estágio 2.
Para remover as skills gerenciadas, use `kata --uninstall antigravity`.

### CLI Python (via PyPI ou checkout)

#### Instalação global (requisito principal e básico)

O `kata` é chamado pelas skills de todos os frontends e precisa estar no PATH
global do sistema para funcionar em todos os repositórios e projetos. A
instalação por usuário (`pipx install kata-dev` sem `--global`) coloca o
binário em `~/.local/bin`, que só existe no PATH de terminais que carregam o
seu shell; apps GUI (Antigravity, OpenCode, Claude Code) e sandboxes de
terminal normalmente não o enxergam. O sintoma é o agente relatando
`command not found` ao tentar rodar `kata`.

```bash
# pipx ≥ 1.5
sudo pipx install --global kata-dev

# pipx < 1.5: mesmo efeito, com os diretórios globais explícitos
sudo env PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin \
  pipx install kata-dev

command -v kata             # confira qual binário o shell resolve
/usr/local/bin/kata --version   # confirma o binário global fora do checkout
/usr/local/bin/kata --install all   # skills para os frontends detectados
/usr/local/bin/kata --doctor        # confere a instalação
```

Se outro `kata` aparecer antes no PATH (um `.venv` ativado, por exemplo), o
`command -v` mostra esse; o binário global continua em `/usr/local/bin/kata`.
Para os agentes, é o global que importa.

Para atualizar ou remover a instalação global, use os mesmos diretórios:

```bash
# pipx ≥ 1.5
sudo pipx upgrade --global kata-dev
sudo pipx uninstall --global kata-dev

# pipx < 1.5
sudo env PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin pipx upgrade kata-dev
sudo env PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin pipx uninstall kata-dev
```

Em projeto aberto por SSH/remote, repita a instalação global **no host
remoto**: é lá que o agente executa `kata`; a instalação na máquina local não
basta.

#### Instalação por usuário (alternativa)

Se você não tem `sudo` e usa o kata apenas em terminais que carregam o seu
PATH, a instalação por usuário ainda funciona:

```bash
pipx install kata-dev
pipx ensurepath      # adiciona ~/.local/bin ao PATH; reabra o shell
command -v kata
```

Ela não é equivalente à global: agentes GUI e sandboxes podem não encontrar o
binário. Nesses ambientes, use o caminho absoluto ou autorize o bypass do
sandbox no host.

A partir do checkout (desenvolvimento):

```bash
# As extras `dev` trazem o ruff/pytest/pytest-cov que `kata --check-only`
# executa — instalar só `pip install -e .` deixa o entry point de CI sem
# ferramenta e reprovando sempre (R10-32).
pip install -e '.[dev]'
```

Sem precisar instalar no ambiente (pipx/uv isolam o pacote e o binário na
primeira execução):

```bash
# Uso pontual — não instala nada permanente (bom para CI/headless)
pipx run --spec . kata --version
uv tool run --from . kata --version

# Instalação permanente por usuário (CI ou uso só em terminal)
pipx install .
uv tool install . --force
```

Para a instalação global a partir do checkout, troque `kata-dev` por `.` nos
comandos globais da seção anterior (tanto `--global` quanto a forma com
`PIPX_HOME`/`PIPX_BIN_DIR`); assim o binário vai para `/usr/local/bin` e
continua refletindo o código do checkout.

Todas as rotas usam o mesmo entry point `kata.cli:main` do
`pyproject.toml` — `pip`, `pipx` e `uv` apenas entregam o binário de jeitos
diferentes. `kata --install` copia as skills do wheel e funciona sem clonar
o repositório; `make install` / `make install-claude-code` (symlinks para o
checkout) continuam como fluxo de desenvolvimento local.

Os dois modos convivem, e `kata --install` migra o fluxo dev para o de
cópia quando pedido: symlinks do Kata são **adotados** — substituídos pela
cópia, sem `--force` e sem deixar `.bak`. Se um link aponta para uma skill
editada localmente (conteúdo diferente do empacotado), ele não é adotado:
`kata --doctor` mostra o estado como `MISTO` e nomeia quais são link e quais
são cópia.

### O que o projeto alvo precisa

O kata é aplicado a um projeto (não a este repositório). Para o `--check-only`
e o JUDGE descobrirem o que verificar, o projeto alvo deve ter:

- **`pyproject.toml`** — o kata lê `[tool.coverage.run] source` para saber o
  que medir no coverage. Sem ele, cai no fallback `src`.
- **`.kata/config.yaml`** *(opcional)* — declara os comandos de lint/test/
  coverage do projeto quando não são Python (ex.: `eslint`, `vitest`,
  `go test`). Sem ele, valem os defaults Python (ruff/pytest/pytest-cov).
- **`.kata/<task>.yaml`** — criado por `kata --init <nome>`; é o registro da
  tarefa que o ciclo lê e grava a cada fase.

Sem `pyproject.toml` nem `.kata/config.yaml`, o kata assume um projeto Python
com `src/` e `tests/` — se o seu projeto não é assim, declare o config.

## Distribuição (PyPI)

| | |
|---|---|
| Pacote | [`kata-dev`](https://pypi.org/project/kata-dev/) no PyPI |
| Comando | `kata` (o `pyproject.toml` registra `kata.cli:main`) |
| Python | 3.11 e 3.12 (declarado em `requires-python` e nos classifiers) |
| Licença | MIT |
| Changelog | [`CHANGELOG.md`](CHANGELOG.md) — o que mudou em cada versão |

O wheel leva o código e os **assets** (`src/kata/assets/`: agentes, subagente
e as skills dos seis frontends). Por isso `kata --install` funciona sem
checkout, e o PyPI é a rota de quem só quer o CLI e as skills:

```bash
sudo pipx install --global kata-dev   # requisito básico; pipx < 1.5: use a
                                      # forma com PIPX_HOME/PIPX_BIN_DIR acima
kata --version                        # versão instalada
sudo pipx upgrade --global kata-dev   # atualizar
sudo pipx uninstall --global kata-dev # remover o pacote (as skills ficam: use
                                      # `kata --uninstall all` antes, se quiser)
```

**Só o CLI não instala skill nenhuma.** As skills entram com
`kata --install opencode|claude-code|pi|tau|codex|antigravity|all`, que copia os assets para o config
dir do frontend; `kata --doctor` mostra o que está instalado, o modo (link,
cópia ou misto) e se a versão das skills bate com a do pacote em execução.

O texto desta página é o `README.md` deste repositório (`readme` no
`pyproject.toml`); a documentação técnica fica em
[`DOCUMENTATION.md`](DOCUMENTATION.md). Publicar uma versão nova é o
[`RELEASING.md`](RELEASING.md) — e toda versão publicada precisa de seção no
`CHANGELOG.md`, que um teste cobra.

## Uso

### No OpenCode

| Comando | Ação |
|---------|------|
| `@kata` | Ciclo interativo completo |
| `@kata --init nome-da-tarefa` | Cria tarefa e executa FIT + THINK |
| `@kata --check-only` | Só verificação (CI/snapshot) |
| `@kata --plan nome-da-tarefa` | Modo planejamento: FIT + THINK, para sem modificar código |
| `@kata --task nome` | Retoma tarefa existente |
| `@kata --task nome --judge` | Verificação adversarial (caça fraudes) |
| `@kata --task nome --report` | Relatório outcome-first |
| `@kata --task nome --audit` | Gradua as fases: followed / skipped / faked / degraded |

### No Claude Code

A skill `kata` recebe os mesmos argumentos que o agente OpenCode, passados
como texto após o nome (ex: `/kata --init nome-da-tarefa`):

| Comando | Ação |
|---------|------|
| `/kata` | Ciclo interativo completo |
| `/kata --init nome-da-tarefa` | Cria tarefa e executa FIT + THINK |
| `/kata --check-only` | Só verificação (CI/snapshot) |
| `/kata --plan nome-da-tarefa` | Modo planejamento: FIT + THINK, para sem modificar código |
| `/kata --task nome` | Retoma tarefa existente |
| `/kata --task nome --judge` | Verificação adversarial (caça fraudes) |
| `/kata --task nome --report` | Relatório outcome-first |
| `/kata --task nome --audit` | Gradua as fases: followed / skipped / faked / degraded |

### CLI Python

```bash
kata --init minha-tarefa       # Cria .kata/minha-tarefa.yaml (num terminal,
                               # segue para FIT + THINK; sem terminal, só o
                               # template, com FIT/THINK por responder)
kata                            # Ciclo interativo completo
kata --check-only               # Só VERIFY (lint + test + coverage)
kata --verify-task minha-tarefa --criterion-met  # VERIFY gravado na tarefa
                                   # (gate do ciclo curto: roda o mesmo e
                                   # escreve verify.* no .kata/<task>.yaml)
kata --artifact-task minha-tarefa  # Calcula as linhas devidas (INTENT/AUTH/
                                   # PENDING/TWINS) e grava artifact.*
kata --plan                     # Modo planejamento: FIT + THINK, para
kata --plan --task minha-tarefa # Planeja tarefa específica
kata --task minha-tarefa        # Retoma tarefa específica
kata --task minha-tarefa --report  # Relatório outcome-first
kata --doctor                      # As skills de fase estão instaladas?
                                   # (parcial sai 1; domain adapters ausentes, a
                                   # skill opcional kata-agile e o subagente
                                   # kata-advisor ausentes só avisam)
kata --install all [--force]       # Instala as skills nos seis frontends (ou
                                   # opencode, claude-code, pi, tau, codex,
                                   # antigravity), o agente @kata no OpenCode e
                                   # o subagente kata-advisor onde o host aceita
                                   # (OpenCode, Claude Code, Codex, Antigravity)
kata --uninstall all               # Remove só o que o --install criou
kata --task minha-tarefa --audit   # Gradua fases (followed/skipped/faked/degraded)
kata --task minha-tarefa --judge   # Verificação adversarial (caça fraudes)
kata --task minha-tarefa --judge --json  # Mesmo veredito como objeto JSON no
                                   # stdout (texto humano no stderr)
```

Se `kata` não estiver no `PATH`, a instalação não está completa para uso pelos
harnesses: refaça a instalação global (seção [CLI Python](#cli-python-via-pypi-ou-checkout))
e confirme com `command -v kata`. `python -m kata` só funciona no
interpretador onde o pacote foi instalado com `pip` — com `pipx`, só o binário
`kata` existe, que é a forma que as skills usam.

### Argumentos do CLI

| Flag | Default | Descrição |
|------|---------|-----------|
| `--plan` | `False` | Modo planejamento: FIT + THINK, não modifica código |
| `--verify-task` | (nenhum) | Roda lint/teste/coverage de uma tarefa e grava `verify.*` + `status` nela. É o gate do ciclo curto: `--check-only` não grava nada e não combina com `--task` |
| `--criterion-met` | (pergunta) | Só com `--verify-task`: afirma que o `done` do THINK foi satisfeito (`--no-criterion-met` nega). Sem terminal e sem a flag, recusa em vez de assumir |
| `--artifact-task` | (nenhum) | Calcula as linhas devidas (INTENT/AUTH/PENDING/TWINS) e grava `artifact.*` sem perguntas, mesmo em um terminal. Sai 1 quando falta linha devida |
| `--judge` | `False` | Verificação adversarial (re-executa checks, caça fraudes); exige tarefa com `status: approved` |
| `--require-verified` | `False` | Só com `--judge`: exige o veredito exato `VERIFIED` para sair 0. Sem a flag, ressalvas e falta de evidência verificável não reprovam |
| `--report` | `False` | Gera relatório outcome-first de tarefa concluída |
| `--audit` | `False` | Gradua as fases da tarefa: followed / skipped / faked / degraded |
| `--doctor [FRONTEND]` | todos | Confere as skills de fase de todos os frontends ou só do selecionado. Não combina com outros modos nem com `--task` |
| `--profile` / `--sizing` | `False` | Mostra o perfil do projeto e, se houver diff, a faixa e a rota sugerida. Com `--task`, mede a janela da tarefa (`base_commit..worktree`) em vez do diff contra `HEAD`. Não cria tarefa nem altera arquivos |
| `--install FRONTEND` | (nenhum) | Copia as skills empacotadas para `opencode`, `claude-code`, `pi`, `tau`, `codex`, `antigravity` ou `all`. Pi, Tau e Codex só são instalados se o executável estiver no `PATH`; o Antigravity também é detectado pelo config dir existente |
| `--uninstall` | (nenhum) | Remove as skills do `--install` (só o que o Kata criou) |
| `--force` | `False` | Só com `--install`: guarda personalização existente em `.bak` e substitui |
| `--ruff-paths` | `src/ tests/` | Caminhos para ruff check |
| `--test-paths` | `tests/` | Caminhos para pytest |
| `--ignore` | (nenhum) | Caminhos para ignorar no pytest |
| `--cov-source` | auto-detectado | Pacote fonte para coverage: lê `[tool.coverage.run] source` do `pyproject.toml`, com fallback `src` |
| `--gate` | `verify.gate`, senão `70` | Gate mínimo de coverage (%) |
| `--trusted-base` | (nenhum) | Só com `--judge`: ref que o agente não controla (ex.: `origin/main` no CI); o piso do diff vira `merge-base(ref, HEAD)` e o teto do YAML é ignorado; sem merge-base (ex.: clone raso) sai 1 sem julgar |
| `--json` | `False` | Com `--judge`, `--audit`, `--doctor`, `--verify-task`, `--check-only` ou `--profile`: imprime um objeto JSON no stdout (`mode`, `exit_code`, o resultado do modo e `error` se ele parar antes) e manda o texto humano para o stderr |

Essas flags configuram os **defaults Python**. Um papel declarado em
`.kata/config.yaml` roda verbatim, e as flags de caminho daquele papel
deixam de valer.

## Projetos que não são Python

Quem sabe verificar um projeto é o projeto. Declare os comandos em
`.kata/config.yaml`, ao lado dos arquivos de tarefa:

```yaml
verify:
  profile: declared
  lint: npx eslint src tests
  test: npx vitest run
  coverage: npx vitest run --coverage
  coverage_pattern: 'All files\s+\|\s+([\d.]+)'
  gate: 80

advisor:
  enabled: true                        # ativa revisão adversarial semântica (Estágio 2)
  model: <provedor>/<modelo>#<variante> # opcional: o CLI só repassa a string ao host
  effort: high                         # nível de esforço/thinking do host, se ele tiver
  skip_trivial: true                   # bypass automático se fit.trivial == true
```

Quando o comando de coverage já roda a suíte inteira, `coverage_runs_tests:
true` tira `tests_pass` do exit code dele e dispensa `test` — a suíte roda uma
vez em vez de duas. O comando não pode aplicar o gate por conta própria (nada
de `--cov-fail-under`): quem confere o `gate` é o kata, pelo percentual.

```yaml
verify:
  lint: python3 -m ruff check src tests
  coverage: python3 -m pytest tests -q --cov --cov-report=term-missing
  coverage_runs_tests: true
  gate: 80
```

Com `profile: declared`, só rodam os comandos declarados (ao menos um).
Um projeto Node pode declarar apenas `test: [node, --test]`, sem lint ou
coverage. Em um monorepo poliglota, cada papel pode chamar um script do
projeto que combina as ferramentas e propaga as falhas. Sem o perfil
explícito, continuam valendo os defaults Python para papéis omitidos.

Executar os comandos e inspecionar o diff dos testes são coisas diferentes.
A inspeção do JUDGE usa heurísticas de nome e sondas para Python, JS/TS, Go,
Ruby, Rust, Java/Kotlin, C#, PHP, Swift e Elixir/ExUnit. Para testes fora das
convenções de nome, declare os caminhos exatos, relativos à raiz do repositório:

```yaml
verify:
  profile: declared
  test: [npm, test]
  test_files: [checks/smoke.cjs, checks/api.sh]
```

`test_files` complementa as heurísticas do JUDGE: não seleciona o que o
runner executa. Se um teste alterado não tiver sonda (como `checks/api.sh`),
o JUDGE registra um ponto cego mesmo que o comando de testes passe.

## Fases do Ciclo

### 0. FIT (classificação da tarefa)

Inspirado no fit gate do [The Fable Method](https://github.com/Sahir619/fable-method).
Classifica a tarefa antes de investir esforço:
- **Triviality gate**: 1 arquivo, <10 linhas, sem busca → vá direto a VERIFY
- **Rotas**: code-loop, plan-first, question, research, inference

### 1. THINK
Declarar problema, assumptions, alternativas e unknowns antes de codar — e o
**critério de sucesso** (`done`), declarado antes da evidência (Fable Step 1).
Budget de investigação: 2 buscas sem resultado → pare e pergunte ao usuário.

### 2. SIMPLIFY
Verificar se o código é mínimo — sem abstrações especulativas (YAGNI) ou
configurabilidade não solicitada.

### 2.5 INTENT
Verificar que código, teste e spec concordam antes de mudar comportamento.
Ordem de autoridade em conflito: usuário > spec > testes > código. Não edite
até resolver o conflito.

### 3. SURGICAL
Validar arquivo-por-arquivo que cada mudança rastreia direto ao pedido,
sem efeitos colaterais.

### 4. VERIFY
Rodar lint + teste + coverage (gate >= 70%) e confrontar o critério `done`
declarado no THINK com o resultado final. Os comandos vêm de
`.kata/config.yaml` quando o projeto os declara; senão, são os defaults
Python (ruff, e pytest com pytest-cov numa execução só: o exit code é dos
testes e o gate é conferido na linha `TOTAL`). `verify.started_at` é gravado
antes dos checks: se o host matar o processo por timeout, o `--report` avisa
que o VERIFY não terminou, em vez de a tarefa ficar sem rastro.
**Hard bound** (Fable Step 5): após 3 tentativas falhas, a tarefa é devolvida
ao usuário (`hand back`) com o que foi tentado, o output real e a hipótese
atual — em vez de repetir o fix-verify indefinidamente.

### 4.2 TWIN CHECK
Defeito corrigido? O mesmo padrão costuma existir em outros lugares — busque
no projeto inteiro e registre o resultado. "Sem defeito" ≠ "não chequei".

### 4.5 ARTIFACT
Verificar que as linhas devidas estão no relatório: INTENT (comportamento
mudou), AUTH (ação irreversível), PENDING (follow-up prescrito e não tomado),
TWINS (defeito corrigido e varredura registrada).

### 5. REPORT
Relatório outcome-first documentando o que foi feito, com caveats honestos.

### AUDIT (modo CLI)
`kata --audit` gradua as fases da tarefa como **followed** / **skipped** /
**faked** (afirmado sem observação — o padrão R7-1), nomeando o risco concreto
de cada skip/fake. Equivalente ao `/fable-method audit`.

### JUDGE (opcional)
Verificação adversarial em dois estágios complementares:

1. **Estágio 1: Verificação Mecânica (Determinística)**: O CLI Python (`kata --judge`)
   re-executa as verificações afirmadas, confronta o diff com o relatório e caça fraudes em 7
   categorias (weakened checks, false completion, scope creep, unauthorized action, spec betrayal,
   debris, baseline tampering). Se reprovado ou com falha, o ciclo para imediatamente.
2. **Estágio 2: Verificação Semântica Adversarial**: Se o Estágio 1 for aprovado e a tarefa
   não for trivial (`fit.trivial == false`), um revisor adversarial caça o que linter não alcança:
   testes tautológicos, desvios sutis de especificação, complexidade YAGNI e edge cases.
   O Estágio 2 **não exige modelo específico**: vale o revisor do host (subagente `kata-advisor`,
   no OpenCode, no Claude Code, no Codex e no Antigravity), o checklist de quatro itens na
   conversa principal no Pi e no Tau, ou o mesmo checklist numa sessão sem advisor — sempre com saída ancorada
   em `arquivo:linha`. Item não checado vira caveat; estágio inteiro não verificado nunca produz
   VERIFIED. As diretrizes opcionais ficam em `.kata/config.yaml` (`advisor:`).

Se o juiz mecânico não encontrar fraude mas também não tiver tido como observar — nada
re-executado (o caso de todo toolchain que não é Python), ou teste numa
linguagem cujos padrões ele não lê — o veredito é **UNVERIFIABLE**, não
VERIFIED, e os pontos cegos vêm listados. "Não consegui olhar" não é
reportado como "está tudo certo".

## Diretório de Trabalho

O kata usa `.kata/` na raiz do projeto. Cada tarefa é um arquivo YAML:

```
.kata/
  minha-tarefa.yaml
  bug-fix-123.yaml
```

## Desenvolvimento

```bash
make build-skills          # gera os seis frontends e src/kata/assets/ de phases/+domains/
make check-skills          # falha se o gerado estiver desatualizado
make test                  # pytest + coverage (usa PYTHONPATH=src)
make package               # constrói o wheel/sdist e confere contra src/kata/assets/
make lint                  # ruff check
make format                # ruff format
make format-check          # reprova drift de formatação (o lint não vê)
make install                # instala agente + skills no OpenCode
make uninstall               # remove symlinks do OpenCode
make install-claude-code     # instala skills no Claude Code
make uninstall-claude-code   # remove symlinks do Claude Code
make paper                   # compila paper/jserd/paper.pdf (exige TeX Live)
```

Para publicar uma versão no PyPI, siga [`RELEASING.md`](RELEASING.md); toda
versão publicada precisa da seção dela em [`CHANGELOG.md`](CHANGELOG.md), e um
teste reprova se o número do `pyproject.toml` não tiver seção.

`make test` já aponta para `src/`; rodar `pytest` direto exige
`pip install -e '.[dev]'` (o conftest aborta se `kata` vier de outro lugar).

## Compatibilidade

O schema `.kata/<task>.yaml` é compatível com o `.karpathy/` do mushin — um
agente local anterior ao kata, de repositório privado do autor, que não faz
parte deste pacote nem é distribuído com ele. A nota existe apenas para quem
já tinha tarefas nesse formato; quem instala `kata-dev` do zero não precisa
dela. Para migrar tarefas existentes:

```bash
ln -s .karpathy .kata   # symlink preserva acesso ao legado
```

Tarefas podem declarar um domínio (`coding`, `devops`, `data-analysis`,
`research`, `docs`). O domínio padrão é
`coding`; os demais carregam um adapter de `domains/` (fonte única, gerado
para todos os frontends). Domínio sem adapter conhecido roda com aviso,
sem o adapter — ver `domains/TEMPLATE.md` para criar um novo.

## Estrutura

```
kata/
├── README.md                          ← esta página; é também o texto publicado no PyPI
├── CHANGELOG.md                       ← o que mudou em cada versão (teste cobra a atual)
├── DOCUMENTATION.md                   ← referência técnica completa
├── RELEASING.md                       ← processo de publicação no PyPI
├── phases/                            ← FONTE ÚNICA dos prompts (12 arquivos:
│                                         kata.md + as 10 skills de fase +
│                                         kata-agile, o ciclo curto). É aqui
│                                         que se edita; o resto é gerado.
├── opencode/                          ← GERADO (make build-skills)
│   ├── agent/kata.md                  ← Agente @kata (OpenCode)
│   └── skills/kata-*/SKILL.md         ← 15 skills (10 de fase + 4 domain
│                                         adapters + kata-agile; TWIN CHECK
│                                         vive no orquestrador)
├── claude-code/                       ← GERADO (make build-skills)
│   └── skills/kata-*/SKILL.md         ← 16 skills (orquestrador kata + as 15
│                                         acima)
├── pi/, tau/, codex/ e antigravity/  ← GERADO: 16 skills por harness
├── domains/                           ← FONTE ÚNICA dos domain adapters
│   ├── TEMPLATE.md                    ← schema de um adapter (não gera skill)
│   ├── kata-devops.md                 ← adapters (um .md por skill kata-*)
│   ├── kata-data-analysis.md
│   ├── kata-research.md
│   └── kata-docs.md
├── MANIFEST.in                        ← sdist leva só o pacote (poda tests/, eval/, paper/)
├── src/kata/
│   ├── cli.py                  ← CLI (orquestra as 9 fases + audit + judge + install)
│   ├── install.py              ← `kata --install`: copia as skills empacotadas
│   ├── assets/                 ← GERADO (make build-skills): espelho do gerado
│   │                             que viaja no wheel (lido via importlib.resources)
│   ├── report.py               ← I/O de relatório/auditoria (S7-refactor)
│   ├── fit.py                  ← Lógica do fit gate (diff_stats, is_trivial)
│   ├── config.py               ← .kata/config.yaml (comandos do projeto alvo)
│   ├── skills.py               ← Preflight: as skills de fase estão instaladas?
│   ├── verify.py               ← Lógica de verificação (lint/teste/coverage)
│   ├── judge.py                ← Lógica adversarial (caça fraudes)
│   ├── __init__.py             ← Versão do pacote
│   └── __main__.py             ← Entry point para `python -m kata`
├── eval/                       ← Cenários de trap adversarial (python3 eval/run_traps.py)
├── scripts/
│   ├── build_skills.py                                 ← Gera os frontends a partir de phases/
│   ├── install.sh / install.ps1                        ← Instalação no OpenCode
│   └── install-claude-code.sh / install-claude-code.ps1 ← Instalação no Claude Code
└── tests/                      ← Testes pytest (ver `make test` para cobertura)
```

## Licença

MIT
