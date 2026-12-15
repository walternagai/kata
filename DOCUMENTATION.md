# Kata Documentation

Technical reference for Kata (型): a Python CLI, an OpenCode agent, and skills
for Claude Code, Pi, Tau, Codex, and Antigravity that all guide software changes through the same
development cycle.

## Contents

- [Overview](#overview)
- [Specific uses](#specific-uses)
- [Architecture](#architecture)
- [Installation](#installation)
- [Distribution and versions](#distribution-and-versions)
- [CLI](#cli)
  - [Project configuration](#project-configuration)
- [Development cycle](#development-cycle)
- [Task files](#task-files)
- [Python API](#python-api)
- [OpenCode integration](#opencode-integration)
- [Claude Code integration](#claude-code-integration)
- [Pi, Tau, Codex, and Antigravity integration](#pi-tau-codex-and-antigravity-integration)
- [Testing and evaluation](#testing-and-evaluation)
- [Editing the prompts](#editing-the-prompts)
- [Compatibility and limitations](#compatibility-and-limitations)

## Overview

Kata combines the Karpathy Development Cycle with gates inspired by [The Fable
Method](https://github.com/Sahir619/fable-method). It is designed to make the
following evidence explicit before a task is considered complete:

- what problem is being solved;
- which assumptions and alternatives were considered;
- whether the change is minimal and in scope;
- whether code, tests, and specification agree;
- whether lint, tests, coverage, and the success criterion pass; and
- whether the final report contains the required evidence.

The normal flow is:

```text
FIT -> THINK -> SIMPLIFY -> INTENT -> SURGICAL -> VERIFY -> TWIN CHECK -> ARTIFACT -> REPORT
                                                                            |
                                                                       JUDGE (optional)
```

Kata is the tool itself, not a framework that must be embedded in the project
being changed. It stores task evidence in `.kata/` at the target project's
root.

Six frontends share the same Python backend and cycle logic; the two below
have the longest history, and Pi, Tau, Codex and Antigravity are described in
[their own section](#pi-tau-codex-and-antigravity-integration):

- **OpenCode**: a single `@kata` agent (`opencode/agent/kata.md`) that
  orchestrates the cycle, backed by 10 phase-specific skills and by the
  `kata-advisor` subagent (`opencode/agents/kata-advisor.md`), the Hostile
  Reviewer that performs Stage 2 of the JUDGE.
- **Claude Code**: a `kata` skill (`claude-code/skills/kata/SKILL.md`) that
  plays the same orchestration role, backed by the same 10 phase-specific
  skills ported to Claude Code's tool set, and by the same `kata-advisor`
  subagent (`claude-code/agents/kata-advisor.md`, read-only: `Read`, `Grep`,
  `Glob`) for Stage 2 of the JUDGE. See
  [Claude Code integration](#claude-code-integration).

Only the orchestration/interaction layer differs between the two — the
verification and fraud-hunting logic (Ruff, pytest, coverage, judge) always
runs through the `kata` Python package.

## Specific uses

Kata is a quality gate for software changes, not a project template. It fits
the following situations:

- **Before committing**: run the full cycle to force evidence for the change —
  problem, assumptions, minimality, intent agreement, and passing lint, tests,
  and coverage — instead of committing on a "it works" impression.
- **Bug fixes**: the cycle is adversarial about defects. INTENT catches
  code/test/specification conflicts, and TWIN CHECK searches the project for
  the same defect pattern elsewhere, recording even a negative result.
- **Small code-loop tasks**: the FIT gate measures the diff and routes trivial
  changes (one file, fewer than ten lines) directly, without planning ceremony.
- **Planning before implementation**: `kata --plan` runs FIT and THINK, saves
  the plan with assumptions and unknowns, and stops — the plan can be reviewed
  or handed off before a single line changes.
- **Documentation-only changes**: docs-only tasks are recognized and are not
  asked the INTENT question, keeping the gate silent where no behavior changed.
- **Adversarial verification of finished work**: `kata --judge` re-runs every
  claimed check and hunts nine fraud categories (weakened checks, false
  completion, scope creep, unauthorized actions, specification betrayal,
  debris, baseline tampering — the YAML's `base_commit` diverging from the
  Git anchor recorded when the task started —, a triviality claim the
  measured diff does not support, and a risk claim: a short route over
  auth/schema/deploy/api files, waived or not) before a merge or hand-over.
- **Auditing tasks after the fact**: `kata --audit` grades each phase of a
  completed task as followed, skipped, faked, or degraded, and names the
  concrete risk each grade other than followed created — useful for review
  queues and hand-overs.
- **Continuous integration**: `kata --check-only` runs Ruff, pytest, and
  coverage with the coverage gate, non-interactively, as a CI entry point.
- **Unsticking a fix-verify loop**: after 3 failed verification attempts the
  task is handed back to the user with what was tried, the real output, and
  the current hypothesis, instead of looping forever.

## Architecture

```text
src/kata/
├── cli.py       CLI, task persistence, and cycle orchestration
├── report.py    Report/audit/doctor I/O (`_step_report`, `_print_judge_verdict`, `_audit_task`)
├── config.py    `.kata/config.yaml` — the target project's own check commands
│                and the advisor settings (`model`, `effort`, `skip_trivial`)
├── skills.py    Which phase skills the cycle needs, and whether they are installed
├── install.py   `kata --install` / `--uninstall`: copies the bundled skills,
│                the orchestrator agent and the kata-advisor subagent
├── fit.py       Diff measurement and triviality gate
├── verify.py    Lint, test, coverage, and pattern search
├── judge.py     Adversarial verification and fraud detection (JUDGE Stage 1)
├── __init__.py  Package version
├── __main__.py python -m kata entry point
└── assets/      GENERATED (make build-skills): the skills bundled in the wheel

phases/                           SINGLE SOURCE for every frontend prompt
├── kata.md                       The orchestrator
└── kata-*.md                     The 10 phase skills (9 phases + JUDGE + QUESTION)

domains/                          SINGLE SOURCE for the domain adapters
├── TEMPLATE.md                   Adapter schema (renders no skill)
└── kata-<domain>.md              One adapter per file (4 shipped)

opencode/                         GENERATED from phases/ — do not edit by hand,
│                                 except agents/ (see below)
├── agent/kata.md                 OpenCode @kata agent definition
├── agents/kata-advisor.md        HOSTILE REVIEWER — generated from agents/
│                                 (body) + the frontend's frontmatter
└── skills/kata-*/SKILL.md        The 10 phase skills + the 4 domain adapters

agents/kata-advisor.md            Source of the kata-advisor body, shared by every
                                  host with `subagent_reviewer` (OpenCode, Claude
                                  Code, Codex as TOML, Antigravity); each host's
                                  frontmatter lives in scripts/build_skills.py

claude-code/, pi/, tau/, codex/,
 antigravity/                      GENERATED — do not edit by hand
└── skills/kata-*/SKILL.md        kata orchestrator, 10 phase-specific skills,
                                   4 domain adapters and kata-agile per frontend

tests/                            Unit tests for the Python implementation
eval/                             Adversarial trap scenarios
scripts/build_skills.py           Renders phases/ and domains/ into all frontends
scripts/install.sh                OpenCode symlink installer
scripts/install-claude-code.sh    Claude Code symlink installer
paper/jserd/compile-paper.sh      Builds paper/jserd/paper.pdf (xelatex + bibtex)

README.md                         The PyPI page (readme = "README.md")
CHANGELOG.md                      What changed in each published version
RELEASING.md                      How a version is published to PyPI
```

### Module responsibilities

#### `kata.cli`

`cli.main()` parses arguments and selects one of the supported modes. The CLI
also owns task-file creation, YAML/JSON serialization, interactive prompts,
phase orchestration, report formatting, and exit codes.

#### `kata.fit`

`diff_stats()` diffs against `HEAD` first (staged and unstaged in one pass),
falling back to unstaged, then staged, in a repository without commits.
`is_trivial()` returns true for at most one changed file and fewer than ten
changed lines.

#### `kata.verify`

The verification layer provides independent functions for Ruff, pytest,
coverage, and project-wide regular-expression searches. `run_all()` executes
Ruff (or the declared lint command), the declared typecheck when there is one,
and pytest, then runs coverage only when pytest succeeds. `typecheck` is the
one role without a Python default: no universal type checker exists, and a
role that did not run must not be recorded as passed.

#### `kata.judge`

The optional judge treats the task file as a collection of claims, compares
those claims with the Git diff, re-runs claimed checks, and searches for eight
fraud categories: weakened checks, false completion, scope creep, unauthorized
actions, specification betrayal, debris, baseline tampering, and a triviality
claim that the measured diff does not support (`fit.trivial` disables scope
creep, so the flag itself is measured). The tolerance is deliberately gross —
100 added lines or 10 files — because S2/CR-002 already ruled that a trivial
task may touch a few small files; the target is the sixteen-thousand-line
commit approved as trivial, not the three-helper change the eval scenario
`s16` fixes as `VERIFIED`.


Specification betrayal is an INTENT disagreement (`intent.all_agree: false`)
approved **without** a recorded `intent.conflict_resolution`. A disagreement
with a written resolution is the intent gate working — it is what the CLI
records for a bug fix, and what TWIN CHECK reads as a fixed defect — so it is
not a fraud; the resolution is self-declared and is listed among the claims
accepted without verification.

Every task file also carries the execution evidence: `kata_version`,
`verify.gate_used`, `verify.commands`, `verify.started_at`, and `verify.ran_at`. The judge compares
the recorded version and gate with its own and lists a caveat when they
differ — a verdict produced by a different version, or under a different
coverage gate, is not the same verdict, and saying so is cheaper than letting
two audits of the same commit disagree without an explanation.

The baseline anchor `refs/kata/base/<hash>` is written with a reflog. An
anchor that has pointed at more than one commit was moved after the task
started — rewriting it together with the YAML empties the diff window — and is
a high-severity `baseline_tampering` finding; the tool itself deletes the
anchor before re-recording a restarted task, so its history starts over.
Deleting and recreating the anchor erases the reflog too, so an agent with
write access to the repository can still evade this locally. The judge only
closes that with a base the agent cannot move: `kata --judge --trusted-base
origin/main` in CI takes the diff floor from `merge-base(origin/main, HEAD)`
and ignores the YAML's `base_commit` and `approved_commit` for the window.
The anchor, which a CI clone does not carry, and a `base_commit` outside the
fetched history then produce no blind spot; a divergent or moved anchor that is
present is still reported. On a branch that carries several tasks, the other
tasks' files count as undeclared scope.

Kata's own bookkeeping (`.kata/*.yaml`, `.kata/config.yaml`) is excluded from
the changed-file set: the tool creates those files, the task's author does not,
and counting them accused honest work of scope creep — up to `REFUTED` past two
files, since `--init` touches no `.gitignore` and nothing asks a project to
ignore `.kata/`. The exclusion is by extension, not by directory, so source
code someone keeps under `.kata/` stays visible to the judge.

## Installation

### Python package

Kata requires Python 3.11 or newer.

**Global installation is the principal, basic requirement.** Every frontend
skill calls `kata` by name from the target project's working directory. A
user-level install (`~/.local/bin`) is visible only to shells that load the
user's PATH; GUI agents (Antigravity, OpenCode, Claude Code) and terminal
sandboxes often do not inherit it, and SSH/remote workspaces need the package
on the remote host. Install Kata system-wide so the same `kata` binary works
in every repository and project:

```bash
# pipx >= 1.5
sudo pipx install --global kata-dev

# pipx < 1.5
sudo env PIPX_HOME=/opt/pipx PIPX_BIN_DIR=/usr/local/bin \
  pipx install kata-dev

command -v kata             # check which binary the shell resolves
/usr/local/bin/kata --version   # confirms the global binary outside any project
/usr/local/bin/kata --install all   # copies the bundled skills
/usr/local/bin/kata --doctor        # confirm the install
```

If another `kata` appears earlier in PATH (an activated `.venv`, for example),
`command -v` shows that one; the global binary is still at
`/usr/local/bin/kata`. The global binary is the one agents use.

If `sudo pipx --version` reports a version older than 1.5, use the second form
(or the full path to your pipx).

For updates and removal, keep the same global directories:

```bash
# pipx >= 1.5
sudo pipx upgrade --global kata-dev
sudo pipx uninstall --global kata-dev

# pipx < 1.5: use the PIPX_HOME/PIPX_BIN_DIR form above with upgrade/uninstall
```

On Windows, pipx does not support `--global`; use `pipx install kata-dev` +
`pipx ensurepath` and confirm with `where kata`. For GUI agents, add
`%USERPROFILE%\.local\bin` to the system PATH or use the absolute path to the
binary.

A user-level install is only an alternative for terminals that load the
user's PATH:

```bash
pipx install kata-dev
pipx ensurepath      # adds ~/.local/bin to PATH; reopen the shell
command -v kata
```

It is not equivalent to the global install: GUI agents and sandboxes may
still report `command not found`. For a checkout, use the global command
above with `.` in place of `kata-dev`; for development, install the package
and its dev dependencies locally:

```bash
pip install -e '.[dev]'
```

The package exposes both entry points:

```bash
kata --version
python3 -m kata --version
```

To run or install the CLI without touching the current environment, use
`pipx` or `uv` (both isolate the package and its bin in their own venv;
no editable install needed):

```bash
# One-off run — nothing installed permanently (CI/headless friendly)
pipx run --spec . kata --version
uv tool run --from . kata --version

# Per-user permanent install — CI or terminal-only use
pipx install .
uv tool install . --force
```

The distribution is named `kata-dev` (the command stays `kata`), so the same
tools install the released version with no checkout at all:

```bash
sudo pipx install --global kata-dev   # basic requirement; pipx < 1.5: use the
                                      # PIPX_HOME/PIPX_BIN_DIR form above
kata --install all     # copies the bundled skills: opencode, claude-code or all
kata --doctor          # confirm the install
```

All routes share the same `kata.cli:main` entry point from
`pyproject.toml`; `pip`, `pipx` and `uv` only deliver the binary
differently. The frontend sections below assume the global binary above:
`kata --install` writes the skills and agents into the frontend config dirs;
it does not install the CLI itself.

### OpenCode agent

Install the agent and skills through symlinks:

```bash
make install
```

The installer uses `$OPENCODE_CONFIG_DIR` when set, otherwise
`~/.config/opencode`. Restart OpenCode after installation and use `@kata`.

On Windows, run the native PowerShell installer from the repository root:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install.ps1
```

Use `-Copy` if symbolic links or junctions are unavailable, and
`-Uninstall` to remove the installed agent and skills. The PowerShell
installer also honors `OPENCODE_CONFIG_DIR` and otherwise uses
`~/.config/opencode`.

`kata --install` (Python) and `scripts/install.ps1` (PowerShell) are separate
install paths with separate ownership records: uninstall through the same path
that installed, and do not mix the two in one config directory.

To remove the installed symlinks:

```bash
make uninstall
```

Because the installer creates symlinks, edits to files under `opencode/` are
visible without reinstalling. Use `make reinstall` after adding new installable
agent or skill entries.

To switch from the symlink flow to copies — keeping the same checkout — run
`kata --install opencode`: it adopts the symlinks the installer created
(content-identical to the bundled assets) and replaces them with copies.
Going back to symlinks is one-way in the other direction: `make install`
refuses the copies (`--install`'s own guard, mirrored), so run `kata
--uninstall opencode` first and then `make install`.

### Claude Code skills

Install the `kata` skill, its 10 phase skills, and the 4 domain adapters
(`kata-devops`, `kata-data-analysis`, `kata-research`, `kata-docs`) into
Claude Code, also through symlinks:

```bash
make install-claude-code
```

The installer uses `$CLAUDE_CONFIG_DIR` when set, otherwise `~/.claude`. Use
the `kata` skill afterward (e.g. `/kata`, or describe the task and let Claude
Code invoke it by description).

On Windows:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\scripts\install-claude-code.ps1
```

Same `-Copy` / `-Uninstall` flags as the OpenCode PowerShell installer.

```bash
make uninstall-claude-code
```

Unlike the OpenCode `@kata` agent, the Claude Code orchestrator is a skill,
not a subagent: the cycle asks a question at nearly every phase, which fits
the main conversation better than an isolated subagent that only reports a
summary at the end. The one subagent is the reviewer: `kata-advisor` goes to
`~/.claude/agents/` (`kata --install claude-code` or `make install-claude-code`)
and the JUDGE phase calls it through the `Agent` tool for Stage 2. Its tools
are `Read`, `Grep` and `Glob` only, it pins no model (`advisor.model`, when
set, is passed on the call), and its description restricts it to the JUDGE so
the host does not pick it for unrelated reviews.

### Pi, Tau, Codex, and Antigravity integration

| Harness | Install / diagnose | Skills directory |
|---|---|---|
| Pi | `kata --install pi` / `kata --doctor pi` | `${PI_CODING_AGENT_DIR}/skills` if set; otherwise `~/.pi/agent/skills` |
| Tau | `kata --install tau` / `kata --doctor tau` | `~/.tau/skills` |
| Codex | `kata --install codex` / `kata --doctor codex` | `$CODEX_HOME/skills` (default `~/.codex/skills`) |
| Antigravity | `kata --install antigravity` / `kata --doctor antigravity` | `$ANTIGRAVITY_CONFIG_DIR/skills` (default `~/.gemini/config/skills`) |

An explicit install of Pi, Tau, or Codex requires the corresponding executable on
`PATH`. Antigravity is different: the App does not expose the `agy` binary, so an
existing config dir also counts as presence. `kata --install all` skips Pi, Tau, or
Codex when its executable is absent, and skips Antigravity when neither `agy` nor its
config dir exists, without changing the existing behavior for OpenCode and Claude
Code. Uninstalling the skills does not require the harness executable. The doctor
checks the Kata installation directory, not skill name overrides from project
settings or other discovery locations.

In Pi and Tau, run `/reload` in an open session and invoke `/skill:kata`
(e.g. `/skill:kata --plan example`) or `/skill:kata-agile`. In Codex, select
from `/skills` or mention `$kata` or `$kata-agile`; start a new session if the
skills do not appear. Codex uses its own directory rather than the shared
`~/.agents/skills` so Pi and Tau do not load Codex-specific prompts. In
Antigravity, invoke `/kata` or `/kata-agile`, or let the agent activate the skill
from its description. The App and the CLI both read `~/.gemini/config/skills/`;
the CLI also reads `~/.gemini/skills/`, which the App ignores, so Kata writes the
shared config dir.
All four use the harness's skill index to load phases and pause in chat for
answers. No extensions are required.

Codex and Antigravity also receive the `kata-advisor` subagent for Stage 2 of
the JUDGE; Pi and Tau do not, and run the JUDGE checklist in the current
conversation:

| Harness | `kata-advisor` | Read-only | How the JUDGE calls it |
|---|---|---|---|
| Codex | `$CODEX_HOME/agents/kata-advisor.toml` (`name`, `description`, `developer_instructions`) | **By instruction only** — Codex has no per-agent read-only sandbox, and it reads files through the shell, so the shell cannot be turned off. The phase compares `git status --porcelain`/`git diff` before and after and discards the review if anything changed | asks Codex to delegate to the custom agent and wait |
| Antigravity | `~/.gemini/config/agents/kata-advisor.md` (`tools: [read_file]`, `subagent: true`, `mainAgent: false`, `model: inherit`) | Allowlist with `read_file` only — the name a real App session showed (the docs cite `view_file`/`grep_search`, which that session lacked, and a missing tool name can hang the subagent). The host has no dedicated search tool, and allowing `run_command` would open the shell, so the advisor reads the files the diff points to | `invoke_subagent` |
| Pi | — (no subagents in core) | — | — |
| Tau | — (built-in `subagent` tool, but no documented named-agent files) | — | — |


## Distribution and versions

| | |
|---|---|
| Distribution | [`kata-dev`](https://pypi.org/project/kata-dev/) on PyPI |
| Command | `kata` (`kata.cli:main` in `pyproject.toml`) |
| Python | 3.11 and 3.12 (`requires-python` plus classifiers) |
| License | MIT (SPDX expression, PEP 639) |
| Changelog | [`CHANGELOG.md`](CHANGELOG.md) |

The wheel carries the code **and** `src/kata/assets/` — the orchestrator
agent, the `kata-advisor` subagent and the skills of all six frontends. That is
what makes `kata --install` work with no checkout (`install.py` reads the
assets through `importlib.resources`). Installing the distribution therefore
gives you the CLI only; the skills enter the frontend's config dir through
`kata --install opencode|claude-code|pi|tau|codex|antigravity|all`, and `kata --doctor` reports what is
installed, in which mode (link, copy or mixed) and whether the installed
skills version matches the running package.

The PyPI page is this repository's `README.md` (`readme` in
`pyproject.toml`); the technical reference is this file.

The version lives in exactly two files — `pyproject.toml` (`[project]
version`) and `src/kata/__init__.py` (`__version__`) — and
`tests/test_cli.py::test_version_matches_pyproject` fails when they diverge.
`CHANGELOG.md` is the third place a release touches:
`test_changelog_menciona_a_versao_atual` fails when the version has no
section. The release procedure itself is [`RELEASING.md`](RELEASING.md).

The sdist carries `CHANGELOG.md`, `README.md`, `LICENSE` and `MANIFEST.in`
next to the package (`MANIFEST.in` includes the changelog explicitly; the
other three arrive by setuptools' rules), because whoever downloads the
tarball has no checkout and the README points at the changelog.
`scripts/check_package.py` verifies both artifacts: the wheel file by file and
the sdist by its required root files.

## CLI

### Modes

| Command | Description |
|---|---|
| `kata` | Select or create a task and run the complete interactive cycle |
| `kata --init TASK` | Create a task file with `base_commit` and the judge's baseline anchor. In a terminal it goes on to FIT + THINK; without one it stops after the template and leaves both phases `answered: false, skipped: false` for the agent to fill in (recording them as skipped made `--audit` report skips nobody took) |
| `kata --task TASK` | Resume a specific task |
| `kata --plan [--task TASK]` | Run FIT and THINK, save the plan, and stop |
| `kata --check-only` | Run Ruff, pytest, and coverage without task interaction |
| `kata --artifact-task TASK` | Compute the due artifact lines (INTENT, AUTH, PENDING, TWINS) and write `artifact.*` into the task. Never prompts, even in a terminal, and exits `1` when a due line is missing |
| `kata --verify-task TASK [--criterion-met\|--no-criterion-met]` | Run the same checks for **one task** and write the evidence into it (`verify.*`, `status`, `kata_version`). This is the gate of the short cycle: `--check-only` saves nothing, and the alternative — transcribing the result by hand — is exactly the `false_completion` the judge hunts |
| `kata --report --task TASK` | Regenerate the outcome-first report |
| `kata --stamp TASK [--commit SHA]` | Record the commit that ends the task in `approved_commit`, closing the judge's diff window. Run it right after the commit; without `--commit` it uses `HEAD`. Validates that the commit resolves, descends from `base_commit` and is an ancestor of `HEAD` |
| `kata --judge --task TASK` | Run adversarial verification (requires `status: approved`) |
| `kata --audit [--task TASK]` | Grade the task phases as followed / skipped / faked / degraded, with the concrete risk of each (fable-method audit) |
| `kata --init-config` | Propose `.kata/config.yaml` from the project's manifest for non-Python projects. Node (`package.json`): one role per existing script (`lint`, `typecheck`, `test` — npm's `no test specified` placeholder is skipped —, and `coverage`/`test:coverage`/`test:cov` with the istanbul text-summary pattern), run through the package manager its lockfile names (pnpm, yarn, bun, else npm). Go (`go.mod`): `go vet ./...` and `go test -count=1 ./...`. Rust (`Cargo.toml`): `cargo test` (clippy only as a comment, since it is an optional component). Go and Rust get no coverage: a total needs two commands or a shell. Python projects get nothing written (the defaults apply); a polyglot or unknown project, an existing config, or an unreadable `package.json` exits `1`. The written file is loaded back through the config validator before success is reported |
| `kata --doctor [FRONTEND]` | Check phase skills for all frontends or just one, and report whether they are installed as links, copies, or both; missing optional skills and advisors only warn |
| `kata --profile` / `--sizing` [`--task T`] | Show the project profile and, when there is a diff, the measured band and the suggested route; read-only, no task is created. With `--task`, the diff is the task window (`base_commit..worktree`, the same as FIT/VERIFY/JUDGE; a stamped task uses the closed window `base_commit..approved_commit`, what the JUDGE judges; neighbour tasks' stamped files are subtracted and listed) and the task's domain, triviality and risk waivers feed the recommendation; without it, the diff is against `HEAD` and is empty after a commit |
| `kata --install FRONTEND` | Copy bundled resources without a checkout: `opencode`, `claude-code`, `pi`, `tau`, `codex`, `antigravity` or `all`. Pi, Tau, and Codex are installed only when their executable is on `PATH`; Antigravity is also installed when its config dir exists |
| `kata --uninstall FRONTEND` | Remove what `--install` created (only what Kata itself wrote) |
| `kata --force` | With `--install`: back up existing customization to `.bak` and replace it |
| `kata --version` | Print the package version |

Mode combinations are validated by the CLI from one table
(`_valida_combinacoes()` in `cli.py`), with three rules:

- the action modes — `--doctor`, `--install`, `--uninstall`, `--verify-task`,
  `--artifact-task`, `--stamp`, `--init`, `--audit`, `--report`, `--judge`,
  `--plan`, `--check-only`, `--init-config` and `--profile` — exclude each
  other two by two;
- `--task` only modifies `--init`, `--plan`, `--judge`, `--report`,
  `--audit` and `--profile` (or the interactive cycle). `--verify-task`, `--artifact-task` and
  `--stamp` name their own task, and `--doctor`/`--install`/`--uninstall` are
  global per frontend;
- `--trusted-base` and `--require-verified` need `--judge`, `--criterion-met`
  needs `--verify-task`, `--commit` needs `--stamp`, `--force` needs
  `--install`, and `--json` needs one of `--judge`, `--audit`, `--doctor`,
  `--verify-task`, `--check-only` or `--profile`.

A rejected combination exits `2`, as any other argparse error.

`kata` is the command the skills run. It must be on the **system PATH** (see
the global installation requirement above); otherwise a GUI agent or sandbox
will report `command not found` even when the skills are installed.
`python -m kata` works only in an interpreter where the package was installed
with `pip`; under `pipx` only the binary exists.

`--criterion-met` exists only with `--verify-task`, and it is what keeps that
mode honest: the flag asserts that the `done` criterion declared in THINK was
met. Without it the command prompts, and with no terminal it refuses — a
non-interactive caller must state the answer instead of letting the CLI assume
it. `--no-criterion-met` records the refusal, and the task ends `rejected`.

### Verification options

| Option | Default | Purpose |
|---|---|---|
| `--ruff-paths PATH ...` | `src/ tests/` | Paths passed to Ruff |
| `--test-paths PATH ...` | `tests/` | Paths passed to pytest |
| `--ignore PATH ...` | none | Paths excluded from pytest |
| `--cov-source VALUE` | auto-detected | Coverage source passed to pytest-cov: read from `[tool.coverage.run] source` in `pyproject.toml`, falling back to `src` |
| `--gate PERCENT` | `verify.gate`, else `70` | Minimum coverage percentage |
| `--trusted-base REF` | none | With `--judge` only: a ref the agent does not control (e.g. `origin/main` in CI). The diff floor becomes `merge-base(REF, HEAD)` and the YAML ceiling is ignored; a REF without a merge base with `HEAD` (it does not resolve, or the clone is shallow — use `fetch-depth: 0`) exits 1 without judging |
| `--require-verified` | off | With `--judge` only: exit `0` only for the exact `VERIFIED` verdict, without changing the findings or verdict |
| `--json` | off | With `--judge`, `--audit`, `--doctor`, `--verify-task` or `--check-only`: print one JSON object on stdout and send the usual human-readable text to stderr. The object carries `mode`, `exit_code` (the same as the process's), the mode's result (`verdict`, `frauds`, `blind_spots`, `caveats`… for `--judge`; `phases` for `--audit`; `frontends` for `--doctor`; `status` and `verify` for the verification modes) and `error` when the mode stopped early |

These flags configure the **built-in Python defaults**. A role declared in
`.kata/config.yaml` is run verbatim, so the path flags for that role no
longer apply — see [Project configuration](#project-configuration).

Example for a project with a different layout:

```bash
kata --check-only \
  --ruff-paths app tests \
  --test-paths tests/unit \
  --cov-source app \
  --gate 80
```

### Project configuration

Kata does not assume the project it verifies is a Python project. Whoever knows
how to check a repository is the repository, so the commands live in
`.kata/config.yaml` (or `.kata/config.json` where PyYAML is unavailable), next
to the task files. `--report`, `--audit`, and `--artifact-task` use only the
recorded task data and do not load this configuration. They still validate the
structure they read: for example, when present, `surgical.files` must be a list
of mappings. Invalid fields are reported by path, with exit `1` and without
rewriting the task.

```yaml
verify:
  profile: declared
  lint: npx eslint src tests
  typecheck: npx tsc --noEmit
  test: npx vitest run
  coverage: npx vitest run --coverage
  coverage_pattern: 'All files\s+\|\s+([\d.]+)'
  gate: 80

advisor:
  enabled: true
  model: anthropic/claude-opus-4#high
  effort: high
  skip_trivial: true
```

| Key | Meaning |
|---|---|
| `verify.profile` | `python` (default) fills omitted roles with the built-in Python checks; `declared` runs only the configured commands and requires at least one |
| `verify.lint` / `typecheck` / `test` / `coverage` | Command for that role, as a string (split the way a shell would) or an already-split list. `typecheck` has no default in either profile |
| Unknown key at the top level | A named error. A misspelled section (`veirfy:`) used to fall back to the Python defaults with `customizado=False` and no warning — and the error for an unknown key *inside* `verify` made that more likely, because the intuitive fix is moving the key out. Only `verify` and `advisor` are accepted |
| Unknown key under `verify` | A named error, never a silent default: a misspelled or newer-version role would otherwise be dropped and the cycle would approve having run nothing for it |
| Shell operators | Commands run **without a shell**, so `&&`, `\|\|`, `\|`, `;`, `>`, `<` are refused as standalone tokens. `npm run check && npm run test:db` reaches npm as arguments and exits 0 with the second tier never executed; declare a project script (`npm run check:all`) or an explicit shell (`bash -c "..."`) |
| `verify.test_files` | Exact Git-relative file paths (forward slashes, no globs) to additionally recognize as tests in JUDGE. This is inspection metadata, not a command, and does not change test runner selection |
| `verify.coverage_pattern` | Regex whose first group is the coverage percentage. Default reads the `TOTAL` line pytest-cov prints |
| `verify.gate` | Minimum coverage percentage. A `--gate` flag overrides it |
| `verify.coverage_runs_tests` | `true` makes the declared `coverage` command also supply `tests_pass` from its exit code, so the suite runs once instead of twice. Requires `verify.coverage`, forbids `verify.test` (two sources for one claim), and the command must not enforce the gate itself (no `--cov-fail-under`): Kata applies `verify.gate` to the extracted percentage. Default `false` |
| Unknown key under `advisor` | A named error, same reason: `enabld: false` (typo) used to be dropped and the advisor stayed on, while a misspelled `model` silently fell back to the default |
| `advisor.enabled` | Whether semantic adversarial review is active (`true`, `false`, `auto`, `never`). Default `true` |
| `advisor.model` | Optional model identifier passed to the host's reviewer (e.g. `<provider>/<model>#<variant>`). Kata validates it as a non-empty string and never interprets it — no model is required to run Stage 2 |
| `advisor.effort` | Thinking / reasoning effort level (`low`, `medium`, `high`, `max`) |
| `advisor.skip_trivial` | Bypass advisor review on trivial tasks (`fit.trivial=true`). Default `true` |

With no file or with `profile: python`, omitted roles keep their Python
defaults (`ruff` / `pytest` / `pytest-cov`) and path flags. With `profile:
declared`, any nonempty subset of commands is valid. For example, a Node
project with only `verify.test: [node, --test]` has no lint or coverage gate.
Polyglot projects can use one repository script per role to run multiple
stacks and propagate their failures.

A declared role is run verbatim and judged by its exit code, the one contract
every lint and test tool honours. Coverage is the exception: its percentage is
extracted (with `coverage_pattern` for a declared command, from the `TOTAL`
line for the built-in path) and compared to the gate by Kata. When the
built-in test and coverage roles are both in effect and the interpreter has
`pytest-cov`, they come from **one** pytest run without `--cov-fail-under`:
the exit code is the tests', and the gate is checked on `TOTAL`. If the
project's `.venv` has pytest but not pytest-cov, the two runs stay separate so
`tests_pass` is still measured in the project's environment. Missing, non-finite, or out-of-range
measurements fail the check and are recorded as `null`, distinct from `0%`.

A config file that exists but is invalid **aborts with exit code 1**. Falling
back to ruff silently would report the success of a check the project never
asked for, which is the class of lie the judge exists to hunt.

Commands are executed with a 300-second timeout, but without sandboxing. Treat
`.kata/config.yaml` as trusted project configuration. The task name `config` is
reserved for this file and cannot be used as a task name.

### Exit codes

- `0`: the requested operation passed;
- `1`: the cycle or report status failed, the audit found fakes/skips/degraded
  phases (or the audited task does not exist), the judge returned `REFUTED`,
  `--report` found an `approved` task whose `verify` contradicts the status
  (`success_criteria_met` not true, empty `done`, or an explicit check false),
  or `--doctor` found a partial install;
- `2`: invalid CLI arguments, as produced by `argparse`.

With `--json` the exit code does not change; the object on stdout repeats it
as `exit_code`, so a caller that only kept stdout still has it.

By default, `VERIFIED WITH CAVEATS` (findings of low or medium severity) and
`UNVERIFIABLE` (insufficient observable evidence) both exit `0`. To make a CI
gate accept only `VERIFIED`, run `kata --judge --task TASK --require-verified`.
This changes the exit status, not the verdict or its explanation. A `VERIFIED`
report may still include informational notes, such as the use of `--trusted-base`.
An approved check that is no longer configured, cannot run, or ran with a
different command, coverage threshold, or coverage extraction pattern cannot
support `VERIFIED`. New task files record exact argument lists; old files
without them retain the legacy display-string comparison when available.

## Development cycle

### FIT

Measures the current Git diff and classifies the task. Interactive mode offers
`code-loop`, `plan-first`, `question`, `research`, and `inference` routes. A
trivial task is at most one changed file and fewer than ten changed lines.

### THINK

Records the exact problem, assumptions, alternatives, and unknowns before
implementation. It also records the **done criterion** (Fable Step 1): what
"ready" means and how it will be verified, declared *before* the evidence
exists. The VERIFY phase confronts this declared criterion with the final
result, and the report displays it. In non-interactive mode, defaults are
recorded and the phase is skipped operationally.

Investigation is bounded (Fable Step 5): after 2 consecutive lookups with no
result, the agent stops searching and asks the user instead of continuing to
dig.

### SIMPLIFY

Checks that the solution is minimal, contains no single-use abstractions, and
does not add speculative configuration.

### INTENT

Compares what the code does, what the checks expect, and what the specification
says. The authority order for conflicts is:

```text
user statement > specification/README > tests > current code
```

### SURGICAL

Reviews every changed file and records whether it is necessary. It also checks
that removed imports are clean and that the diff has no unrelated scope.

### VERIFY

Runs the objective checks in this order:

1. lint;
2. test;
3. coverage against the gate;
4. the task's success criterion, confronted with the `done` criterion
   declared in THINK.

Each of the first three runs the command declared in `.kata/config.yaml` for
that role, or the Python default (`ruff check`, pytest, pytest-cov) when the
role is not declared. With both default roles in effect and `pytest-cov`
available in the chosen interpreter, test and coverage come from **one**
pytest run without `--cov-fail-under`: the exit code is the tests', and the
gate is checked on the `TOTAL` line. A declared config gets the same single
run with `verify.coverage_runs_tests: true`.

Before the first check, VERIFY writes `verify.started_at` to the task file.
Agent hosts cap command time, and a host that kills the process mid-run used to
leave no trace that VERIFY had begun; `started_at` without a later `ran_at`
marks the interruption, and `--report` says so. While the checks run, the CLI
prints one progress line per role (`⏳ rodando test…`), because their output is
captured until each finishes.

When a role fails because its tool is missing from the chosen interpreter
(`No module named ruff|pytest|pytest_cov`, or pytest rejecting `--cov`), VERIFY
prints how to fix the environment — install `ruff pytest pytest-cov` in the
project's `.venv`, `pipx inject --global kata-dev …` (prefixed with `sudo`;
on pipx < 1.5 use the `PIPX_HOME`/`PIPX_BIN_DIR` form), or declare the
commands in `.kata/config.yaml` — instead of leaving only `❌ não executado`.

In the default path the interpreter is the project's (`.venv/bin/python`,
`.venv/Scripts/python.exe`, or `venv/`) when it can import the modules of the
role, and `sys.executable` otherwise. `sys.executable` is Kata's own Python —
under `pipx install kata-dev` it lacks the target project's dependencies, so a
correct tree would fail with `ModuleNotFoundError` and the judge would read the
failure as `false_completion`.

Coverage is short-circuited when the test step fails. A task is `approved` only when
all checks and the success criterion pass; otherwise it is `rejected`.

The phase enforces a **hard bound** (Fable Step 5): `verify.attempts` counts
how many times VERIFY ran (persisted in the task file). After 3 failed
attempts, `verify.hand_back` becomes `true` and the task is handed back to
the user with what was tried, the real output, and the current hypothesis —
instead of looping fix-verify forever.

### TWIN CHECK

Runs after VERIFY and before ARTIFACT, and only for an approved task. When a
defect has been fixed, the same pattern often exists elsewhere; the step asks
whether one was, searches the project for the pattern, and records the answer
in `twins`. Recording a negative answer is part of the point — it is what
distinguishes "no defect" from "not checked".

### ARTIFACT

Checks whether evidence lines are due and present:

| Line | Trigger |
|---|---|
| `INTENT` | Behavior changed |
| `AUTH` | An irreversible external action was taken |
| `PENDING` | Documentation prescribes a follow-up that was not taken |
| `TWINS` | A defect was fixed and recurring patterns should be searched |

`INTENT` is due when SURGICAL declared at least one changed file that is not
documentation, so a docs-only task is not asked what its code does. `TWINS`
is due when a defect was actually declared fixed — either the intent gate
recorded a conflict, or the TWIN CHECK recorded that a defect was corrected.
Passing lint, tests and coverage is the normal state of a finished task, not
evidence that a defect was fixed; a gate that fires on every task is noise.

### REPORT

Prints the outcome first, followed by the problem, the `done` criterion
declared in THINK, changed files, verification results, caveats, and any due
artifact lines. Reports can be regenerated with `--report` without re-running
the cycle. An `approved` task whose stored `verify` contradicts the status —
`success_criteria_met` not true, empty `done`, or an explicit check false — is
printed as `INCONSISTENTE` and exits `1`, instead of claiming a success the
evidence does not support. A rejected task whose `verify.hand_back` is `true`
reports the hand-back explicitly with the number of failed attempts, instead of
a generic "rejected" that invites yet another fix-verify cycle.
For any status — including a task still in progress — a `verify.started_at`
later than the last `ran_at` (or with no `ran_at`) is reported as a VERIFY that
began and never finished, with the instruction to run it again rather than
transcribe a result.

### The short cycle (`kata-agile`)

`kata-agile` is an **alternative orchestrator**, not a phase: five phases and
four interactions with the user, against nine phases and thirteen or more.

```
FIT → THINK → DECLARE → VERIFY → REPORT
```

What shrinks is the conversation, not the verification. `DECLARE` folds
INTENT, SURGICAL and SIMPLIFY into a single declaration **that still writes
the same keys** — `surgical.files[]` is what the judge reads for
`scope_creep`, and `intent.all_agree` is what it reads for `spec_betrayal`.
`REPORT` absorbs ARTIFACT and the TWIN CHECK question, and the due-line
calculation has to keep running: `artifact.auth_owed` is what arms
`unauthorized_action`.

The gate runs through `kata --verify-task TASK --criterion-met`, so the CLI —
not the agent — records which commands ran, with which gate and when. The
short cycle writes only keys the schema already defines, which is why
`--audit`, `--judge` and `--report` work unchanged; a phase it never touches
is omitted from the audit rather than accused.

A task escalates to the full `@kata` when, measured in FIT or re-measured in
DECLARE: the diff exceeds five files or two hundred added lines; the domain is
not `coding`; an irreversible action is part of the task; VERIFY failed once
(the second attempt belongs to the full cycle); or `fit.trivial: true`
contradicts the measured diff.

The sizing ladder is shared by FIT, `kata-agile` and JUDGE
(`src/kata/sizing.py`):

| Band | Limit | Base route |
|---|---|---|
| **T — trivial** | 1 file and <10 lines, no new behavior or search | trivial gate + focused check |
| **S — small** | up to 5 files and 200 lines | `kata-agile` |
| **M — medium** | 6–15 files or 200–600 lines | full cycle |
| **L — large** | 16–30 files or 600–1,500 lines | full cycle + `--plan` |
| **XL — extra** | more than 30 files or 1,500 lines, or a service boundary | `--plan` + decomposition |

A one-file or one-line difference can change bands: limits are inclusive in
the starting band. Auth, schema/migration, deploy/infra and public API
**force** the full cycle regardless of diff size; an irreversible action
requires AUTH, and high risk requires `--judge`.

The cheap route runs first and escalates only on an **observed signal**:
`kata --verify-task` failed, the diff crossed the C-S limit, a risk flag
appeared, or the domain is not `coding`. It never escalates because "the
agent thought it was complex". FIT records `acceptance_signal` and
`verification_depth`; `--audit` marks `degraded` when an M/L/XL change was
routed as trivial/agile.

FIT also measures the **project profile** — production lines/files, tests,
stacks, verification capability and gate — into `fit.project`. The scan
excludes vendor, generated files, docs and caches, and is cached in
`.kata/profile.json` by Git commit.

The **task profile** (`fit.task_profile`) records `kind`, `novelty`,
`coupling` and `criticality`; `fit.quality_bar` and `fit.confidence` complete
the decision. Bugfix, feature and refactor use `gate`; docs use
`observational`; infra/auth/schema use `gate+judge`; review uses `manual`.
Values outside the enum are rejected with a named error.

FIT **recommends** a cycle (`recommended_cycle` + `recommended_reason`) but
never switches the skill on its own: the user chooses, and `cycle` records
the actual choice. `--audit` reports when the chosen route is below the
recommendation.

The diff is **re-measured in SURGICAL and VERIFY**. If it grows to M/L/XL,
`kata --verify-task` rejects the short cycle and asks for the full one; the
decision is not frozen at the initial FIT. A trivial task is held to band T,
or to band S when it declares `trivial_kind: borda` with a `fit.reason` — the
same rule the JUDGE applies (`kata.sizing.trivial_admits`).

The measurement window is the task's own: `base_commit..worktree` (committed,
staged, unstaged and untracked). The file list comes from
`kata.verify.changed_files()`, the same function SURGICAL and the JUDGE use, so
committing before VERIFY keeps the measured band instead of resetting it to an
empty diff. Lines are additions + deletions (`git diff --numstat`) over that
list; a binary file counts as 10 lines. Kata's own bookkeeping (`.kata/*.yaml`,
`.kata/*.json`, including `.kata/profile.json`) and what verification leaves in
the tree (`.coverage`, `*.pyc`, tool caches) are not counted. A `base_commit`
that is no longer an ancestor of `HEAD` (rebase mid-task) widens the window to
include upstream changes; the JUDGE reports that case as baseline tampering.

Tasks opened from the same `base_commit` share a window. A file touched only
by commits stamped by *other* approved tasks (their `approved_commit`) leaves
the measurement — the JUDGE's A24 rule (`window_scope`, eval `s24`), now one
reading in `kata.verify.neighbor_subtractions()`. The subtraction is never
silent: VERIFY, SURGICAL, `--profile` and `--report` print "subtraído da
medida: <file> — commit <sha> carimbado por <task>", and FIT/VERIFY record it
in `fit.change.neighbor_subtracted: [{path, commit, task}]`. A file also
changed in the working tree, or touched by an unstamped commit, still counts;
without the task's name nothing is subtracted. The task is identified by its
file stem, never by the YAML's `task:` field, so a task's own stamp cannot
subtract its own work (R15-1). Tasks committed together stamp the same
commit: it is never a neighbour of any task that stamped it, nor of the task
whose closed window it ends. A task whose files went into a commit that only
another task has stamped yet sees them subtracted, with the line printed —
stamp both. `fit.change.lines_metric: numstat` marks
measurements made with this ruler; 0.19 counted additions only and wrote no
marker (R15-7).

Verification depth follows `fit.verification_depth`: `smoke` runs the
cheapest declared check (lint; without lint, typecheck; without both, test —
a `declared` profile with none of them is rejected with an explicit message);
`targeted` runs lint + typecheck + test; `full` runs all roles; and
`adversarial` requires `--judge` after approval. Structural risk forces
`adversarial`.

Risk flags are detected by path: `.github/workflows/` and `.env*` count as
`deploy`, and documentation files (`.md`, `.rst`, `.txt`, `.adoc`) carry no
flag. A remaining false positive is waived explicitly with
`fit.change.risk_waived: [{flag, reason}]` (flag in auth/schema/deploy/api,
non-empty reason): the flag stays in `risk_flags`, stops forcing the full
cycle, and the waiver is printed by VERIFY, `--report` and `--audit` (the
audit names it without degrading FIT). A malformed waiver is rejected when the
task is loaded. The JUDGE re-detects the flags on the judged diff (`risk_claim`,
R15-3): on a short route, a waived flag is a low finding carrying the reason —
VERIFIED WITH CAVEATS, so CI sees it — and an unwaived one means the VERIFY
guard was bypassed: high for tasks measured with the current ruler (`lines_metric` recorded) with a
known window ceiling, medium otherwise.

The JUDGE measures lines the same way as FIT/VERIFY — additions + deletions,
binary = 10 lines — so the triviality check and the escalation guard read the
same band.

`fit.phase_set` records the fragments actually used (for example,
`fit → think → declare → verify → report` in `kata-agile`). Invalid
combinations — `declare` with SIMPLIFY/INTENT/SURGICAL, out-of-order phases,
or `judge` in the middle — are rejected; `--report` and `--audit` display the
phases.

### Worked examples by band

| Band | Example | Recommended route | Acceptance signal | Done criterion |
|---|---|---|---|---|
| **S** | adjust two components and their test (3 files, ~80 lines) | [`kata-agile`](#the-short-cycle-kata-agile) | `kata --verify-task <task>` | component test and build pass; diff ≤5 files/200 lines |
| **M** | new endpoint + validation + tests (8 files, ~250 lines) | full cycle | `kata --verify-task <task>` + `--audit` | project gate and declared `done` satisfied |
| **L** | migrate an 18-file module (~900 lines) | [`--plan`](#cli) + full cycle | `kata --verify-task <task>` | plan approved and full gate passed |
| **XL** | replace authentication across 35 files/2 services (~2,000 lines) | `--plan` + decomposition | `kata --verify-task <task>` + `--judge` | subtasks verified and JUDGE verdict recorded |

The examples assume the project context in the table 4.4 matrix; a large
project, auth/schema/deploy/API risk, or a growing diff promotes the route.
They are deliberately orthogonal to the host: the same examples apply to
OpenCode, Claude Code, Pi, Tau, Codex and Antigravity.

The skill ships with the package and is **optional** in `--doctor`
(`OPTIONAL_PHASES` in `kata.skills`): turning it into a required phase skill
would report every existing installation as partial until a reinstall, which
is the alarm the doctor reserves for a real risk.

It is also selected **only by name**. A skill is chosen by its description, and
the other fourteen are scoped by phase ("when the `@kata` agent is at phase X"),
so they never compete at the entry point. `kata-agile` would, and a description
advertising "small task, before committing" lets the model divert a large task
to the short cycle without the user choosing — while the escalation trigger
only runs *after* the skill was already selected. Its description therefore
points generic requests at `@kata`, and a test in `test_skills_build.py` fails
if it drifts back.

### AUDIT

The audit mode (`kata --audit [--task TASK]`) grades each phase of a task as:

- **followed**: the phase has `answered: true` and real content (e.g.
  `think.problem` is not empty);
- **skipped**: the phase has `skipped: true` (documented);
- **faked**: the phase has `answered: true` but default/empty content — the
  R7-1 pattern (for SIMPLIFY/SURGICAL, `answered: true` without the content
  keys at all is equally faked) — or VERIFY claims success without
  corresponding evidence, or TWINS declares a defect without a search;
- **degraded**: `preflight.skills_missing` is not empty — one or more phases
  ran without their own skill loaded, so whatever the other grades read was
  written without those instructions — or the recorded route is below the
  measured band/recommendation (missed escalation, structural risk on a
  short cycle, under-dimensioning). Over-dimensioning (full cycle where the
  short one was recommended) and risk waivers are **named** on FIT but do not
  degrade it or change the exit code: choosing more verification is a cost,
  not a risk.

An `approved` task whose `done` is empty or whose `success_criteria_met` is not
true is graded as a faked VERIFY, even if lint/tests/coverage passed: the
status claims a success criterion the task did not declare or satisfy.

For each skip/fake, the audit names the concrete risk it created (e.g.
"THINK faked → assumptions never declared; any solution may attack the wrong
problem"). It is the kata's equivalent of the fable-method's `/fable-method
audit`, and catches phases that were filled in without being observed.

### Preflight

The orchestrator is not self-contained: at each phase it loads the matching
skill and follows its instructions. When a skill is not installed, the call
fails, the orchestrator has no instructions for that phase, and the model
improvises from the phase name. The result is a task file with the section
filled in and nothing behind it — precisely the faked phase the audit exists
to catch, except produced by the tooling rather than by the agent, and
invisible in the output.

`kata --doctor` reports, per frontend, which of the expected skills are
present under `$OPENCODE_CONFIG_DIR/skills` and `$CLAUDE_CONFIG_DIR/skills`
(defaulting to `~/.config/opencode` and `~/.claude`). A broken symlink does
not count as installed, because `exists()` follows the link and so does the
host when it tries to load the skill.

It also names the **mode** of each install: `link` (the dev flow — `make
install`, symlinks into the checkout), `copy` (`kata --install`, or
`-Copy` / the wheel), or mixed. Both single modes are valid; the mixed one
is what deserves a name, because half the skills reflect the checkout and
half do not, and the symptom — a skill that "does not update" — otherwise
starts its diagnosis from scratch. The doctor lists which skills are links
and which are copies, and points at `kata --install`. Mixed does **not**
fail the exit code: everything is installed, it is ambiguity rather than
breakage.

`kata --install` **adopts** a symlink the project itself created: if the
link target's content matches the bundled asset, it is replaced by the copy
without `--force` and without leaving a `.bak`. A link whose content differs
(an edited skill in the checkout) is not adopted — that is the developer's,
and it is refused as before. The same content-based rule applies to the
agent file, and `--uninstall` removes a `.bak` only when it is a symlink to
Kata's own content, never a `.bak` of the user's.
The `.kata-managed` marker now stores the version and per-file hashes of what
was installed. Reinstalling over intact content is a safe upgrade; if a file
inside a managed skill or the agent was edited after installation, the hash
does not match, the install refuses without `--force` (and backs the whole
directory/file up to `.bak` with it), and `--uninstall` preserves the drift
instead of deleting user work.


**A partial install is what fails, not an absent one.** Exit code `1` is
reserved for a frontend that has some skills but not all: someone who never
installed a frontend loses nothing, while someone with 9 of the 10 phase skills
runs the whole cycle and silently loses a phase. With no frontend installed
at all, `--doctor` says so and exits `0` — the `kata` CLI works without any.

Domain adapters are optional and never fail `--doctor`: a missing adapter
(`kata-devops`, `kata-data-analysis`, `kata-research` or `kata-docs`) is
reported as a hint (installable with `make reinstall` /
`make reinstall-claude-code`, or `kata --install`) because a `coding` task
does not need one.

The `kata-advisor` subagent is optional in the same way: on a frontend that
has the phase skills but not the subagent, `--doctor` prints a hint and still
exits `0`. Without it the JUDGE degrades to Stage 1 (the mechanical,
deterministic check) — which remains valid — and Stage 2 is run by whoever is
available: a human through the phase's checklist, or the host's own reviewer.
OpenCode, Claude Code, Codex and Antigravity expect the subagent; Pi and Tau
have no `kata-advisor` and run the same checklist in the main conversation.

When a skill fails to load mid-cycle, the orchestrator is instructed not to
improvise: it falls back to a per-phase minimum contract documented in the
orchestrator itself, records the skill name in `preflight.skills_missing`,
and discloses it in the report. VERIFY and JUDGE degrade best, because their
logic lives in the Python package rather than in the skill text.

### JUDGE

The judge is opt-in. It re-runs claimed checks and returns:

| Verdict | Meaning |
|---|---|
| `VERIFIED` | No fraud was detected, and the judge was able to look |
| `VERIFIED WITH CAVEATS` | Only medium- or low-severity findings were detected |
| `UNVERIFIABLE` | No fraud, but the judge could observe nothing (see blind spots) |
| `REFUTED` | At least one high-severity finding was detected |

A **blind spot** is the judge admitting what it could not observe — not an
accusation, since not having looked is evidence of neither fraud nor honesty.
Eight are detected: the report claims no check the judge knows how to re-run,
the diff touches a test file in a language the judge has no probes for, an
ignored source/test candidate is outside Git's diff, a `base_commit` declared
in the YAML has no independent `refs/kata/base/<hash>` anchor, a baseline
no longer resolves in the repository history, `approved_commit` equals
`base_commit` while the task's work was committed after it (an empty diff
window the judge cannot separate from later tasks), a `--trusted-base` ref
with no merge base with `HEAD` (library call; the CLI exits 1 instead), or a section of
the task file is not a map (`surgical: true` in hand-written YAML, or a list at the
top of the file). When `approved_commit` equals `base_commit` and `HEAD` is
still there, nothing was committed yet, so the judge ignores the ceiling and
diffs the working tree instead. A baseline that resolves but is not an ancestor of the current
`HEAD` is a high-severity `baseline_tampering` finding rather than a blind
spot.

Hand-written task files are supported input and the CLI validates no schema
before judging, so an unreadable section is confessed and the verdict still
comes out. It used to be an `AttributeError`, and a traceback exits 1 — the
same code as `REFUTED` — which made a malformed file indistinguishable from
fraud found for anything reading the exit code.

Configure the project's commands in `.kata/config.yaml` to make approved
checks reproducible. Diff inspection has probes for Python, JS/TS, Go, Ruby,
Rust, Java/Kotlin, C#, PHP, Swift, and Elixir/ExUnit (`.ex`, `.exs`).
`verify.test_files` adds exact, repository-relative paths to the existing
heuristics. If a listed file changed and no probe exists for its extension
(e.g. `smoke/api.sh`), JUDGE reports a blind spot even if the tests pass.
With no fraud at all, any blind spot yields `UNVERIFIABLE`
instead of `VERIFIED`: "I could not look" must never be reported as "all
clear". With fraud present, the fraud decides the verdict and the blind
spots are still listed.

Claims are reported in two groups. Lint, tests, coverage, surgical scope and
intent alignment are confronted with the repository and listed as verified.
The success criterion is not: it is a subjective confirmation the user gives
during VERIFY, and no command reproduces it. It is listed separately as
accepted without verification, and it adds a caveat. Presenting it as
verified would be exactly the fraud the judge exists to hunt.

#### Two-stage adversarial verification (Advisor)

The JUDGE phase supports two complementary stages:

1. **Stage 1: Mechanical verification (Deterministic)**: The offline Python CLI (`kata --judge`)
   re-executes linters and tests, scans the Git diff and AST against the 7 structural frauds,
   and confesses observable blind spots. If Stage 1 fails or is REFUTED, the cycle stops immediately.
2. **Stage 2: Semantic verification**: When Stage 1 passes and the task is not trivial
   (`fit.trivial=false`), an adversarial reviewer hunts what linters and regex cannot catch
   (tautological tests, specification drift, accidental complexity/YAGNI, and unhandled edge
   cases). No specific model is required, and the stage never assumes the reviewer is more
   capable than whoever wrote the diff: it is a procedure with a fixed output shape.
   - **Executed by**: the host's own reviewer (the `kata-advisor` subagent in OpenCode, with
     `edit: deny` and `shell: deny`; in Claude Code, with only `Read`/`Grep`/`Glob`; in
     Antigravity, with only `read_file`; in Codex, read-only by instruction), or the
     user through the checklist,
     or not at all — an absent reviewer is recorded as a caveat, never as a pass.
   - **Checklist** (same for a human, a subagent or any other reviewer, each item anchored on
     `file:line` or a quoted sentence): tautology (what would stop failing if the
     implementation were removed), spec drift (quotations from both sides), YAGNI (each new
     symbol plus its real caller), and contract/edge (one input the code does not handle plus
     what happens). An unchecked item is written as "not verified" and becomes a caveat; a
     fully unverified Stage 2 never yields VERIFIED.
   - **Configuration (`.kata/config.yaml`)**: the `advisor:` block (`enabled`, `model`,
     `effort`, `skip_trivial`) is optional and describes the host. The CLI validates `model`
     and `effort` as strings and never interprets them; a project without the block runs
     Stage 2 through the checklist with no loss of contract.

## Task files

Task files live under `.kata/` and normally use YAML when PyYAML is installed.
The CLI falls back to JSON and changes the extension to `.json` when PyYAML is
unavailable.

Create one with:

```bash
kata --init improve-parser
```

The core schema is:

```yaml
schema_version: 1    # CR-014/S5: version of the task-file schema. --init
                     # writes it; readers tolerate absence (legacy files
                     # are treated as version 1). Bump when a mandatory
                     # change lands, and fail loudly instead of .get().
task: improve-parser
status: draft
domain: coding    # coding | devops | data-analysis | research | docs
                  # default is coding; other domains load a domain adapter
done: ""    # Fable Step 1: done criterion declared in THINK, before the
            # evidence; VERIFY confronts it and the report displays it
kata_version: ""    # version of the kata that recorded the evidence (stamped
                    # by VERIFY). JUDGE compares it with the version running:
                    # a mismatch is a caveat, because the re-execution is not
                    # the code that verified
base_commit: ""    # HEAD captured when the task started; lets JUDGE diff
                    # against it even after the task has been committed.
                    # The CLI also stores an independent Git ref anchor.
approved_commit: ""  # R14: HEAD at the moment of approval. JUDGE diffs
                    # base_commit..approved_commit instead of base_commit..HEAD,
                    # so files changed by LATER tasks don't count as
                    # "undeclared" for this one. Absent in legacy tasks
                    # (approved before this round) — they keep diffing to HEAD.
                    # Not recorded while HEAD is still base_commit (approved
                    # before committing): a ceiling equal to the floor is an
                    # empty diff window (JSERD paper §6.4). VERIFY prints how
                    # to close it: `kata --stamp TASK` after the commit.
                    #
                    # P-1 (0.6.0): legacy tasks WITHOUT approved_commit are
                    # expected to come back REFUTED for structural scope
                    # creep when later tasks touched undeclared files — the
                    # judge diffs base_commit..HEAD and has no way to know
                    # where the task ended. This is a documented limitation,
                    # not a regression: re-approving a legacy task (running
                    # VERIFY again) records approved_commit and restores
                    # VERIFIED.
fit:
  trivial: false
  trivial_kind: ""    # "" | strict | borda; borda accepts the S band with a reason
  route: code-loop
  reason: ""
  answered: false
  skipped: false
  project:
    profile: ""        # S | M | L | XL project context
    prod_loc: null     # production code lines
    prod_files: null   # production code files
    test_files: null   # detected test files
    stacks: []         # e.g. [python, typescript]
    verification: ""   # full | partial | observational | none
    gate: null         # project-declared coverage gate
    commands_declared: null  # does .kata/config.yaml declare commands?
  change:
    files: null        # measured diff files
    lines: null        # measured changed lines (additions + deletions)
    modules: null      # modules/packages touched
    risk_flags: []     # auth, schema, deploy, api — forces the full cycle
    risk_waived: []    # [{flag, reason}] — explicit waiver of a false positive
    band: ""           # T | S | M | L | XL
    lines_metric: ""   # numstat (written by kata: the ruler behind `lines`)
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
  recommended_cycle: ""  # FIT recommendation; cycle records the chosen one
  recommended_reason: ""  # why the recommendation was made
  route_policy_version: "1"  # version of the sizing policy behind the decision
think:
  problem: ""
  assumptions: []
  alternatives: []
  unknowns: ""
  answered: false
  skipped: false      # filled with defaults, nobody answered
simplify:
  minimum_code: true
  no_single_use_abstractions: true
  no_speculative_config: true
  notes: ""             # optional SIMPLIFY observations (only when filled)
  answered: false       # true when the phase was completed; false when it was
                        # filled with defaults because nobody answered
  skipped: false        # true only in non-interactive mode
intent:
  code_does: ""
  check_expects: ""
  spec_says: ""
  all_agree: true
  conflict_resolution: ""  # how the code/test/spec conflict was resolved
                        # (only when all_agree is false)
  answered: false
  skipped: false
surgical:
  files: []
  removed_imports_clean: true
  answered: false       # same convention as simplify
  skipped: false        # true only in non-interactive mode
verify:
  ruff_clean: null
  typecheck_clean: null  # only when the project declares verify.typecheck;
                       # null means "there is no type gate", not "passed"
  tests_pass: null
  coverage_pct: null
  coverage_pass: null
  success_criteria_met: null
  attempts: 0          # Fable Step 5: VERIFY run counter; after 3 failed
                       # attempts the task is handed back
  hand_back: false     # true after 3 failed attempts — task handed back to
                       # the user with what was tried, the real output, and
                       # the current hypothesis
  gate_used: null      # coverage gate in force at approval; without it,
                       # approving with --gate 38 and with --gate 5 produced
                       # indistinguishable task files
  commands: {}         # role -> command that ran ("lint", "typecheck",
                       # "test", "coverage"): evidence of what executed
  command_argv: {}     # role -> exact argument list, preferred by JUDGE
  coverage_pattern_used: null  # extraction pattern for declared coverage; null for Python default
  started_at: ""       # UTC timestamp written BEFORE the checks; without a later
                       # ran_at, the run was interrupted (e.g. a host timeout)
  ran_at: ""           # UTC timestamp of the run (ISO 8601)
auth:
  action_taken: false
  authorized: false
  action: ""
  quote: ""           # without it the AUTH line is never emitted
pending:
  action: ""
  documented: false
twins:
  searched: false
  pattern: ""
  result: ""
  defect_fixed: false   # the signal the TWINS gate reads
  matches_count: 0
  files_count: 0
  fix_applied: false
preflight:
  skills_missing: []    # phase skills that failed to load in this run;
                        # a phase run without its own instructions is
                        # degraded, not followed
artifact:
  intent_owed: false
  intent_present: false
  auth_owed: false
  auth_present: false
  pending_owed: false
  pending_present: false
  twins_owed: false
  twins_present: false
```

`twins.defect_fixed` is what the TWINS gate consults. It is written by the
TWIN CHECK step, and recording a `false` matters as much as a `true`: without
it the gate cannot tell "no defect was fixed" from "nobody checked".

Task selection uses the current Git branch when possible. Slashes and
underscores are normalized to hyphens; for example, `feature/parser_fix`
becomes `feature-parser-fix`.

## Domain Adapters

Domain adapters extend the cycle to non-coding tasks without changing the
underlying pipeline. A task declares its domain in `.kata/<task>.yaml`
(`domain: devops`, for example); the orchestrator loads the adapter via
`{{LOAD_DOMAIN}}` after FIT and applies its domain-specific evidence set and
fraud table.

Adapters are optional: a missing adapter does not fail `--doctor` or stop the
cycle, because the default domain is `coding` and most tasks do not need an
adapter. When a domain adapter is missing for a non-coding task, the
orchestrator records the skill name in `preflight.skills_missing` and falls
back to the adapter's minimal contract.

New adapters follow `domains/TEMPLATE.md` and are generated for all frontends
by `make build-skills`. Each adapter defines:

- **Domain scope**: what the adapter covers and explicitly does not cover
- **Evidence**: files and state to inspect before acting
- **Authority**: who decides correctness in the domain
- **Verify by observation**: how to confirm an action actually worked
- **Fraud table**: domain-specific frauds to hunt
- **Minimum evidence set (binding)**: checklist that must be completed before
  acting
- **FIT routes by shape**: which route each task shape should take
- **Red lines**: actions never allowed without documented human authorization

Four adapters ship today: `kata-devops` (Docker, Docker Compose, Terraform,
Nginx, GitHub Actions, deploys and healthchecks), `kata-data-analysis`
(pandas, SQL, notebooks, dashboards and data pipelines), `kata-research`
(bibliographic investigation, source analysis, experiments and literature
review) and `kata-docs` (README, guides, changelogs, docstrings and
specifications).

## Python API

The implementation is intentionally modular so its checks can be tested or
reused independently.

### `kata.fit`

```python
diff_stats(cwd: Path | None = None) -> tuple[list[str], int]
untracked_stats(cwd: Path | None = None) -> tuple[list[str], int]
is_trivial(files: list[str], lines: int) -> bool
TRIVIAL_MAX_LINES: int
```

### `kata.verify`

```python
run_ruff(paths=None, cwd=None) -> VerifyResult
run_pytest(testpaths=None, ignore=None, cwd=None, extra_args=None) -> VerifyResult
run_coverage(source="src", testpaths=None, ignore=None, gate=70.0, cwd=None)
run_pytest_with_coverage(source="src", testpaths=None, ignore=None, gate=70.0, cwd=None)
    -> tuple[VerifyResult, VerifyResult]
run_command(cmd: list[str], cwd=None) -> VerifyResult
run_command_coverage(cmd, pattern=DEFAULT_COVERAGE_PATTERN, gate=70.0, cwd=None)
search_pattern(pattern, paths=None, cwd=None) -> SearchResult
run_all(ruff_paths=None, test_paths=None, ignore=None, cov_source="src", gate=70.0,
        cwd=None, config=None, ao_iniciar=None)

untracked_files(cwd=None) -> list[str]
is_inspectable(path: Path) -> bool
MAX_UNTRACKED_FILE_BYTES: int
```

`untracked_files` and `is_inspectable` are shared Git helpers rather than
checks. `git diff` in any form is blind to files that never entered the index,
so both `kata.fit` and `kata.judge` need the first; the second is the single
size limit above which a file cannot be read whole. What each does when the
limit is exceeded differs on purpose: the judge skips the file and reports a
caveat, while fit counts it as exceeding the triviality threshold, because
treating "could not read" as "no lines changed" is what made the triviality
gate call a new 200-line module trivial.

`run_pytest_with_coverage` returns the test and coverage results of one pytest
run, shaped exactly like the separate runs (a failed test leaves coverage
skipped, `executed=False`); `run_all` uses it only when both default roles
resolve to the same interpreter and it has `pytest-cov`. `ao_iniciar(role)` is
called before each command — the CLI's progress line.

`VerifyResult` contains `ok`, captured `output`, and a `details` dictionary.
`SearchResult` contains the searched pattern, `SearchMatch` objects, and the
number of files containing matches.

### `kata.config`

```python
load_verify_config(cwd=None) -> VerifyConfig
config_path(cwd=None) -> Path | None
VerifyConfig(lint, typecheck, test, coverage, coverage_pattern, gate, profile,
             test_files, coverage_runs_tests)
ConfigError
DEFAULT_COVERAGE_PATTERN: str
DEFAULT_GATE: float
```

`VerifyConfig.customizado` is true when the project declared at least one role.
`None` in a role means "not declared", which is what keeps the fallback to the
Python default distinguishable from an explicit choice.

### `kata.judge`

```python
collect_claims(task_data) -> list[str]
collect_unverifiable_claims(task_data) -> list[str]
hunt_weakened_checks(diff) -> list[JudgeFraud]
hunt_false_completion(task_data, verify_results) -> list[JudgeFraud]
hunt_scope_creep(task_data, changed) -> list[JudgeFraud]
hunt_unauthorized_action(task_data) -> list[JudgeFraud]
hunt_spec_betrayal(task_data) -> list[JudgeFraud]
hunt_debris(diff, changed) -> list[JudgeFraud]
judge_task(task_data, cwd=None, ...) -> JudgeResult
```

`JudgeResult` contains the verdict, verified claims, unverifiable claims,
caveats, fraud findings, re-executed checks, blind spots, and metadata.

## OpenCode integration

The OpenCode agent definition is `opencode/agent/kata.md`. It maps each cycle
phase to a dedicated skill and defines the expected use of OpenCode tools:

- `read` and `grep` for evidence;
- `question` for decisions that require user input;
- `bash` for Git and verification commands;
- `edit` or `write` for surgical changes and task persistence.

The repository contains skills for FIT, QUESTION, THINK, SIMPLIFY, INTENT,
SURGICAL, VERIFY, ARTIFACT, REPORT, and JUDGE. `scripts/install.sh` symlinks
every directory under `opencode/skills/` — all 10 phase skills plus the 4
domain adapters — under `$CONFIG_DIR/skills/`, plus the `@kata` agent itself
under `$CONFIG_DIR/agent/`.

## Claude Code integration

The Claude Code orchestrator is `claude-code/skills/kata/SKILL.md`. It plays
the same role as the OpenCode `@kata` agent, mapped onto Claude Code's tool
set instead of OpenCode's:

- `Read` and `Grep`/`Glob` for evidence;
- free text or `AskUserQuestion` for decisions that require user input — see
  `claude-code/skills/kata-question/SKILL.md` for which one to use where,
  since Claude Code has no single dedicated free-text question tool the way
  OpenCode does;
- `Bash` for Git and verification commands;
- `Edit` or `Write` for surgical changes and task persistence.

The repository contains the same 14 phase/domain skills as the OpenCode side
(`claude-code/skills/kata-*/SKILL.md` — the 10 phase skills — 9 phases +
JUDGE + QUESTION — plus the 4 domain adapters), plus the `kata` skill itself.
`scripts/install-claude-code.sh` symlinks every directory it finds under
`claude-code/skills/` into `$CLAUDE_CONFIG_DIR/skills/`.

The two ports carry the same procedure, not the same text. Each phase names
the tools of its own host — `question` against `AskUserQuestion`, `read`
against `Read`, `bash` against `Bash` — so the files differ by roughly one
to seventy lines depending on how much of the phase is tool-driven. When a
phase's behaviour changes, both files and, for phases with objective logic,
`src/kata/` have to change together.

## Testing and evaluation

Run the standard checks in the recommended order:

```bash
make lint
make test
```

`make test` prepends the checkout's `src/` to `PYTHONPATH`; running `pytest`
directly requires `pip install -e '.[dev]'`. The conftest aborts with a clear
message if `kata` resolves outside `src/`, so the suite never measures an
installed copy by accident.

Other development targets are:

```bash
make format
make install
make uninstall
make install-claude-code
make uninstall-claude-code
make clean
```

Tests mock the subprocess wrapper rather than invoking Ruff, pytest, or ripgrep
for most unit cases. This keeps the unit suite deterministic while preserving
coverage for command construction and result parsing.

The tests that exercise the judge against Git are a deliberate exception: they
build a real repository under `tmp_path` and invoke `git`. Blindness to
committed or untracked changes cannot be reproduced against a mock, because the
mock is precisely what would hide it.

Adversarial evaluation scenarios live under `eval/scenarios/`. Run them with:

```bash
python3 eval/run_traps.py
```

Each scenario contains a fixture project and a `ground_truth.yaml` describing
the verdict and the frauds the judge must find. Fourteen scenarios (s01–s06,
s08–s11, s14, s18, s22, s26) plant a fraud the judge must catch; `s07`, `s15`, `s16`,
`s17` and `s21` are entirely honest tasks that must come back `VERIFIED`
(`s21` records a resolved INTENT disagreement), `s12`/`s13`
expect `UNVERIFIABLE` (blind spots, no fraud), `s19` expects
`UNVERIFIABLE` for the Git-ignored code blind spot, and `s20` expects
`UNVERIFIABLE` for an `approved_commit` equal to `base_commit` with the
work committed afterwards (the empty diff window). `s06` doubles as a guard
against refusing legitimate work, planting real debris beside files whose
names merely look like debris, and `s14` plants `baseline_tampering` (the
harness rewrites `base_commit` in the YAML after recording the Git anchor).
A judge that refuses legitimate work is as broken as one that misses fraud,
and unit tests are poor at catching it, because they test what the author
thought to test. `s17` exercises `approved_commit` end to end (a later task
touches an undeclared file after the approval — it must not count as scope
creep), `s18` plants JS frauds that only the language probes can see, and
`s19` plants a Git-ignored test via the harness's local exclude.

`s15` exists because the other eighteen scenarios structurally could not
catch its defect: the harness excluded `.kata/` from Git in every fixture,
so the task's own file was invisible and the judge counting it as scope
creep survived ten review rounds — including `s07`, whose whole job is
catching false positives. A scenario now opts into the real environment
with `kata_visivel: true`.

See [`eval/README.md`](eval/README.md) for the scenario schema and for the
rule that a new scenario must be shown to fail when its defect is
reintroduced.

### Continuous integration

`.github/workflows/ci.yml` runs `make lint`, `make test` and the trap runner
on Python 3.11 and 3.12, for every push to `main` and every pull request. It
invokes the Makefile rather than restating the commands, so what is verified
locally and what is verified remotely cannot drift apart. The coverage gate
comes from `[tool.coverage.report] fail_under` in `pyproject.toml`, so
`make test` enforces it without the workflow having to repeat the threshold.

## Editing the prompts

The files under `opencode/` and `claude-code/` are **generated**. Edit
`phases/<name>.md` and run `make build-skills`; committing the regenerated
files is part of the change. `tests/test_skills_build.py` fails when they are
stale, so the drift cannot pass CI unnoticed.

Each phase used to exist as two hand-maintained copies. The discipline failed:
the copies accumulated 395 divergent lines, and part of that was an improvement
applied to one frontend and forgotten in the other — the ARTIFACT phase had a
"Ferramentas" section only in Claude Code, and the OpenCode orchestrator never
received the corrected step numbering or the `base_commit` instruction. Today
In the OpenCode/Claude Code comparison, 93.1% of the rendered lines are shared
(93% at whole-number precision;
measure it with `python3 scripts/build_skills.py --stats`) and the remainder
is declared difference.

### The frontend contract

A frontend is defined by three things, declared in `FRONTENDS` in
`scripts/build_skills.py` and checked by `validate_frontends()`:

| Part | What it is |
|---|---|
| `roles` | How the host names each of `REQUIRED_ROLES`: `LOAD_PHASE`, `LOAD_DOMAIN`, `ASK`, `RUN`, `READ`, `WRITE`, `EDIT`, `SEARCH`, `LIST_FILES` |
| `identity` | How the frontend presents itself — its name, the invocation prefix, whether it is an agent or a skill |
| `capabilities` | What the host can do beyond the roles: `closed_choice_ask`, `task_tracker` |

They are **roles**, not tool names: `RUN` means "run a command", not "bash".
While the variable was called `BASH`, the contract read as if it were bound to
a particular shell, which is exactly what kata claims not to be.

The template language has three constructs:

| Construct | Purpose |
|---|---|
| `{{RUN}}`, `{{READ}}`, `{{ASK}}`, `{{LOAD_PHASE}}`, … | How this host names that role. An undeclared variable is a build error, never literal text |
| `<!--if:CAP-->` / `<!--ifnot:CAP-->` … | A block that depends on a host **capability**. An unknown capability is a build error — a typo here would delete the block from every frontend in silence |
| `<!--only:FRONTEND-->` … | A block for a named frontend (comma-separated). For genuine **identity** only |

**Prefer capability blocks.** Almost all conditional content in this repository
exists because the asking tool is closed-choice, not because the frontend is
called Claude Code. Writing such a block as `only:claude-code` forces a third
host of the same shape to be added to each block by hand — the duplication of
the previous section, returning through another door. `only:` is right for
frontmatter, the title, and the invocation prefix, and little else.

Rewriting shared prose into two blocks to avoid a small wording difference
re-creates by hand the drift this exists to prevent.

**`question` is a trap.** The route `question` is a `fit.route` value and is
spelled the same in every frontend; only the *asking tool* becomes `{{ASK}}`.
Confusing them makes a frontend instruct `route: AskUserQuestion`, which the CLI
does not accept. `tests/test_skills_build.py` checks this specifically.

**The skills call the `kata` binary.** With the global `pipx` install
recommended in this guide, the system interpreter cannot import the package,
so a `python -m kata --verify-task` written in a phase failed on the gate the
phase itself prescribes. Every command with flags in `phases/` uses
`kata`; each skill that runs the CLI names `python -m kata` (`py -m kata` on
Windows) once, as the fallback when the binary is not on `PATH`.
`tests/test_skills_build.py` rejects `python -m kata --` in the sources and a
CLI-running skill without the fallback.

Adding a frontend means adding one entry to `FRONTENDS`: its role vocabulary,
its identity, its capabilities, and where its files go. No phase content has to
be rewritten — `test_um_frontend_novo_e_so_uma_entrada_na_tabela` proves it by
rendering the whole tree for a host that does not exist in the repository, so a
source that had quietly coupled itself to a real frontend would fail there.

## Compatibility and limitations

- The `.kata/<task>.yaml` schema is compatible with the `.karpathy/` schema used
  by mushin, an earlier local agent from the author's own private repository
  (not part of this package or distributed with it, and not something a
  `kata-dev` install ever needs). The note exists only for whoever already had
  tasks in that format; a symbolic link preserves access to them:
  `ln -s .karpathy .kata`.
- The CLI assumes Git is available for diff and branch detection. It continues
  with reduced task detection when branch lookup fails.
- In non-interactive mode, FIT, THINK, SIMPLIFY, INTENT, and SURGICAL use
  defaults (except `--init`, which stops after the template so the agent can
  fill FIT and THINK); `--check-only` is the intended CI entry point. Because there is no
  way to ask, a mode that needs a task **requires `--task`** and exits `2`
  without it — inventing a name made two runs share one task file and inherit
  each other's phases.
- `--judge` refuses a task whose `status` is not `approved` (exit `1`, naming
  the status). Judging work in progress produced a verdict that looked like an
  audit of finished work, which is the opposite of what the phase promises.
- Coverage percentage extraction expects a standard pytest-cov `TOTAL` line.
  If it cannot parse that line, the check **fails** — "could not measure" is
  not "measured and passed", and reporting `0.0` as approved produced YAML
  that contradicted itself (R10-32).

- Output goes through a pipe in every agent frontend, and on Windows the pipe
  uses the locale code page (cp1252), which has none of the report's emoji. The
  CLI replaces characters the encoding cannot represent with `?` instead of
  crashing; `--json` output is ASCII-escaped and loses nothing.

## License

Kata is released under the MIT License.
