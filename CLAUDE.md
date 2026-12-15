# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

Kata (型) is the tool itself, not a project where kata is applied. It implements the cycle
`FIT → THINK → SIMPLIFY → INTENT → SURGICAL → VERIFY → TWIN CHECK → ARTIFACT → REPORT`
(+ optional `JUDGE`, and `--audit` grades task phases as followed / skipped / faked / degraded),
combining the Karpathy Development Cycle with fit-gate/verification-gate ideas from
[The Fable Method](https://github.com/Sahir619/fable-method).

Six frontends share one Python backend, all **generated from a single source in
`phases/`** (12 files: 10 phase skills, the orchestrator and `kata-agile`), plus adapters from `domains/`
(four shipped: `kata-devops`, `kata-data-analysis`, `kata-research`, `kata-docs`):
- **OpenCode**: `@kata` agent (`opencode/agent/kata.md`) backed by 10 phase skills + the
  4 domain adapters (`opencode/skills/kata-*/`), plus the `kata-advisor` subagent
  (`opencode/agents/kata-advisor.md`) for Stage 2 semantic adversarial review.
- **Claude Code**: `kata` orchestrator skill (`claude-code/skills/kata/SKILL.md`) backed by the same
  10 phase skills + the 4 domain adapters (`claude-code/skills/kata-*/`), plus the same
  `kata-advisor` subagent (`claude-code/agents/kata-advisor.md`, tools `Read`/`Grep`/`Glob`, no
  pinned model) that the JUDGE calls through `Agent` for Stage 2. No orchestrator subagent — the
  cycle is interactive (asks a question at nearly every phase), so it runs in the main
  conversation.
- **Pi and Tau**: `pi/skills/` and `tau/skills/`, with `/skill:kata` and
  `/skill:kata-agile`. Both load phases using `read` and ask users in chat.
- **Codex**: `codex/skills/`, with `$kata` and `$kata-agile`. Uses the Codex
  terminal and patch tools and asks users in chat. The `kata-advisor` is a TOML custom agent
  (`codex/agents/kata-advisor.toml`); Codex has no per-agent read-only sandbox, so read-only is by
  instruction and the JUDGE phase diffs `git status` before/after the review.
- **Antigravity**: `antigravity/skills/`, with `/kata` and `/kata-agile`. The App
  and the CLI read `~/.gemini/config/skills/`; the tool names come from a real App session
  (`read_file`, `write_file`, `edit_file`, `run_command`, `invoke_subagent`; search, glob and
  listing go through `run_command`). Neither the SDK docs (`view_file`/`create_file`/
  `search_directory`/`find_file`) nor the App's hooks/subagents docs (`view_file`/`grep_search`/
  `find_by_name`/`write_to_file`) matched that session — trust a session over the docs, and
  `test_antigravity_usa_os_nomes_da_sessao_real` guards it. Questions stay in chat. The
  `kata-advisor` subagent (`antigravity/agents/kata-advisor.md`) has only `read_file`,
  `mainAgent: false`, and is called through `invoke_subagent`. Pi and Tau have no `kata-advisor`.

Only the orchestration layer differs between frontends; Ruff/pytest/coverage/judge logic always runs
through the `kata` Python package (`src/kata/`).

Full technical reference: [`DOCUMENTATION.md`](DOCUMENTATION.md). Agent-authoring conventions
(this file overlaps with, but is not identical to): [`AGENTS.md`](AGENTS.md).

## Commands

```bash
pip install -e '.[dev]'       # do this first — the suite imports `kata`, and without the
                              # editable install every test file errors with
                              # ModuleNotFoundError before a single assertion runs

make lint && make test        # recommended order before committing
# make test prepends <repo>/src to PYTHONPATH; running pytest directly requires
# `pip install -e '.[dev]'` (conftest aborts if kata resolves outside src/).
make build-skills             # regenerate every frontend (opencode/, claude-code/, pi/, tau/, codex/, antigravity/) from phases/
make check-skills             # fail if the generated files are stale
make lint                     # ruff check src/ tests/ eval/ scripts/
make format                   # ruff format src/ tests/ eval/ scripts/
make format-check             # CI runs this; `ruff check` does not catch format drift
make test                     # pytest tests/ -v --cov (gate 70%); sets PYTHONPATH=src
make package                  # build the wheel/sdist and check the contents against src/kata/assets/

python3 -m pytest tests/test_verify.py::TestRunRuff -v      # a single class
python3 -m pytest tests/test_judge.py -k escrituracao -v    # by name fragment

# Releasing: RELEASING.md — bump both version files, add the CHANGELOG section,
# `make package`, annotated tag, `twine` (not `uv publish`), then verify sha256
# in a clean venv. `test_changelog_menciona_a_versao_atual` fails without it.

make install                  # symlink @kata agent + skills into ~/.config/opencode/
make uninstall
make reinstall                # after adding NEW skill/agent files (edits alone don't need this)
make install-claude-code      # symlink kata skills into ~/.claude/
make uninstall-claude-code

python3 -m kata --doctor      # are the phase skills installed? (partial install exits 1;
                              # missing domain adapters are optional warnings)
python3 eval/run_traps.py     # adversarial JUDGE trap scenarios (eval/scenarios/)
python3 scripts/check_package.py  # wheel contents vs src/kata/assets/ (used by `make package`)
```

CI (`.github/workflows/ci.yml`, Python 3.11 + 3.12) runs `make lint`, `make format-check`,
`make check-skills`, `make test`, the trap runner and `make package` (which builds the wheel and
checks its contents against `src/kata/assets/` — without it a broken `package-data` only showed up
on release day) — all six must pass. The traps are the
one gate `make test` does not cover: `run_traps.py` shells out to `python3 -m kata` with
`cwd` set to a temp fixture, so a *relative* `PYTHONPATH=src` silently stops resolving there
and all scenarios fail with "No module named kata". Install the package instead.

Installers use symlinks (`$OPENCODE_CONFIG_DIR` / `$CLAUDE_CONFIG_DIR`, defaulting to
`~/.config/opencode` / `~/.claude`), so editing files under `opencode/` or `claude-code/` is visible
immediately without reinstalling — `make reinstall` is only needed for newly added installable files.

The `kata` CLI itself (this tool applied to *other* projects) is invoked as `kata` / `python -m kata`
(the skills always use `kata`: under `pipx install kata-dev` the module form cannot import the
package — `test_comandos_das_skills_chamam_o_binario_kata` enforces it). See
[`DOCUMENTATION.md`](DOCUMENTATION.md#cli) for its modes (`--init`, `--plan`, `--check-only`,
`--verify-task`, `--artifact-task`, `--stamp`, `--judge`, `--report`, `--audit`, `--doctor`,
`--install`, `--init-config` — `.kata/config.yaml` proposed from `package.json`/`go.mod`/`Cargo.toml`,
logic in `src/kata/init_config.py`), verification flags (`--ruff-paths`, `--test-paths`, `--cov-source`, `--gate`, and
`--trusted-base` for `--judge` in CI) and `--json` (machine-readable result for `--judge`, `--audit`,
`--doctor`, `--verify-task`, `--check-only`; human text goes to stderr).

## Architecture

```
src/kata/
├── cli.py       CLI, task persistence (.kata/*.yaml), cycle orchestration; mode combinations
│                validated from one table (_valida_combinacoes), --json via _executa_com_json
├── report.py    report / audit / doctor / judge-verdict printing, re-exported by cli
├── config.py    .kata/config.yaml — project check commands (verify) and advisor settings (advisor)
├── skills.py    PHASE_SKILLS / OPTIONAL_PHASES + per-frontend install check (the --doctor preflight)
├── install.py   kata --install / --uninstall / --force: copies the skills bundled in
│                src/kata/assets/ (no checkout needed — pipx install kata-dev has none)
├── fit.py       diff_stats() / is_trivial() — the fit gate
├── verify.py    run_ruff / run_pytest / run_coverage / run_pytest_with_coverage / run_command /
│                search_pattern / run_all(),
│                plus the shared git queries: untracked_files / changed_files
├── judge.py     collect_claims() + the fraud hunters (six hunt_*() plus
│                baseline tampering inside judge_task()) + judge_task()
├── __init__.py  package version
├── __main__.py  python -m kata entry point (excluded from coverage)
└── assets/      GENERATED (make build-skills): the generated tree shipped in the wheel
```

- `fit.py`: `diff_stats()` diffs against `HEAD` first (staged and unstaged in
  one pass), falling back to unstaged, then staged, in a repository without
  commits. `is_trivial()` is true for at most 1 changed file and <10 changed
  lines — this is the triviality gate that lets a task skip straight to VERIFY.
- `config.py`: reads `.kata/config.yaml` in the *target* project — `verify.lint` / `verify.test` /
  `verify.coverage` (string or list), `coverage_pattern`, `gate`, `coverage_runs_tests` (the
  declared coverage command also supplies `tests_pass`, so the suite runs once), and `advisor` configuration
  (`advisor.enabled`, `advisor.model`, `advisor.effort`, `advisor.skip_trivial`). A declared role is run
  verbatim; an omitted one falls back to the Python default. Invalid config raises `ConfigError` and
  the CLI exits 1 rather than silently checking something the project never asked for.
- `verify.py`: independent functions per role; `run_all()` runs lint + test, then coverage only if
  the test step passed (short-circuits on failure). With both Python default roles in effect and
  `pytest-cov` in the resolved interpreter, `run_pytest_with_coverage()` gets both from **one**
  pytest run without `--cov-fail-under` (gate checked on `TOTAL`, R13-3); a `.venv` with pytest but
  no pytest-cov keeps two runs so `tests_pass` is still measured in the project's environment.
  `run_all(ao_iniciar=...)` is the CLI's per-role progress hook. `run_command()` executes a declared command and
  judges it by exit code; `run_command_coverage()` extracts the percentage and applies the gate here,
  because `--cov-fail-under` does not exist outside Python. It also hosts the shared git queries —
  `untracked_files()` and `changed_files()` — so the CLI (SURGICAL's file list) and the judge
  (scope creep) read **one** window, `base_commit..approved_commit`, instead of two that diverged
  when a task was resumed after its commit (2026-10 review, B5). Tests mock `kata.verify._run` (the
  subprocess wrapper) — never invoke real ruff/pytest inside the unit suite.
- `judge.py`: Stage 1 of adversarial verification. Treats a task's `.kata/<task>.yaml` as a set of claims,
  diffs them against Git reality, re-runs claimed checks, and hunts nine fraud categories: weakened checks,
  false completion, scope creep, unauthorized action, spec betrayal, debris, baseline tampering,
  triviality claim and risk claim (a short route over auth/schema/deploy/api — R15-3).
  When Stage 1 passes on a non-trivial task, Stage 2 (semantic review) runs the checklist in
  `phases/kata-judge.md` — by the `kata-advisor` subagent where the host has the
  `subagent_reviewer` capability (OpenCode, Claude Code, Codex, Antigravity), in the main
  conversation on Pi and Tau, or not
  at all (recorded as a caveat). No specific model is required or assumed.
  (`_LANGUAGES`: Python, JS/TS, Go, Ruby, Rust, Java/Kotlin, C#, PHP, Swift); a test in an unlisted language becomes a
  declared blind spot instead of silence. Verdicts: `VERIFIED`, `VERIFIED WITH CAVEATS`
  (medium/low findings only), `UNVERIFIABLE` (no fraud, but nothing could be
  observed — one of eight blind spots), `REFUTED` (any high-severity finding).
  Two rules are easy to break by accident:
  - **Kata's own bookkeeping is not the task's work.** `is_kata_bookkeeping()` keeps
    `.kata/*.{yaml,yml,json}` out of the changed-file set and the synthetic untracked diff.
    Counting it made the judge accuse honest work of scope creep — up to `REFUTED` past two
    files — because nothing asks a project to gitignore `.kata/`. The filter is by extension,
    not by directory, so source code kept under `.kata/` stays visible.
  - **A malformed task file must still produce a verdict.** Hand-written YAML is supported and
    nothing validates a schema before judging, so `_normaliza_task()` coerces `verify` /
    `surgical` / `intent` / `artifact`, a non-map top level, and non-map `surgical.files`
    entries into blind spots. Never reach into those sections with a bare `.get()`: a traceback
    exits 1, the same code as `REFUTED`, which makes a broken file look like fraud found.
- Task files live in `.kata/<task>.yaml` at the *target* project's root (not this repo's own root,
  except when kata is being used on itself). Schema is compatible with mushin's `.karpathy/`
  (`ln -s .karpathy .kata` to migrate) — mushin is an earlier, private, non-distributed agent
  of the author's, not part of this package.
- `skills.py`: `PHASE_SKILLS` is the canonical list the cycle needs. `--doctor` checks each frontend's
  config dir; a **partial** install exits 1 (a missing skill makes the orchestrator improvise the phase),
  an absent one does not. A phase run without its skill is recorded in `preflight.skills_missing` and
  graded `degraded` by `--audit`. `OPTIONAL_PHASES` (today only `kata-agile`, the short cycle
  orchestrator) is warned about, never required: running the full cycle loses nothing without it.
- `install.py`: `kata --install opencode|claude-code|pi|tau|codex|antigravity|all` copies the generated tree bundled in
  `src/kata/assets/` into the frontend config dir — the route for `pipx install kata-dev`, which has no
  checkout to symlink to. On OpenCode it also copies the orchestrator (`agent/kata.md`); on every
  host listed in `Frontend.subagentes` (OpenCode, Claude Code, Codex, Antigravity), the
  `kata-advisor` subagent into `agents/` (`.toml` on Codex). An advisor refusal is
  reported but does not abort the rest (JUDGE degrades to Stage 1), while an orchestrator refusal
  does. `.kata-managed`
  markers prove Kata created a directory or file; user content is kept or moved to `.bak` under
  `--force`, and `--uninstall` removes only what Kata wrote.
- Exit codes: `0` pass, `1` cycle/report/judge failure, audit fakes/skips/degraded, or a partial install
  found by `--doctor`; `2` invalid CLI args (argparse). `--json` never changes the code; the object
  repeats it as `exit_code`.
- `_step_verify(path=...)` writes `verify.started_at` to the task file **before** running checks
  (R13-4): a host that kills the process on timeout otherwise left no trace, and `--report` flags a
  `started_at` newer than `ran_at`. A non-TTY `--init` stops after the template (R13-5) instead of
  recording FIT/THINK as `skipped`.

### Adding or changing a phase skill

**Edit `phases/kata-<phase>.md` — never the files under `opencode/` or `claude-code/`.** Those are
generated by `scripts/build_skills.py`; run `make build-skills` and commit the result.
`tests/test_skills_build.py` fails if they drift.

The `kata-advisor` subagent is neither a phase nor a domain: its body lives in
`agents/kata-advisor.md`, and each host with the `subagent_reviewer` capability declares its own
frontmatter (`advisor` in `FRONTENDS`, `scripts/build_skills.py`). `make build-skills` writes
`<frontend>/agents/` for OpenCode, Claude Code, Antigravity (markdown) and Codex (TOML, body in
`developer_instructions`) plus their mirrors in `src/kata/assets/` — without the
mirror the wheel would ship a JUDGE phase that tells the model to call a subagent the wheel never
installs. `validate_frontends()` fails a host with the capability and no `advisor` (or the
reverse), and `test_capacidade_de_revisor_casa_com_os_subagentes_do_doctor` keeps the build and
`Frontend.subagentes` in `src/kata/skills.py` in agreement.

In the source, `{{RUN}}` / `{{READ}}` / `{{ASK}}` / `{{LOAD_PHASE}}` … expand to how the host names
each **role** in `REQUIRED_ROLES` (an undeclared variable is a build error). Conditional content uses
`<!--if:CAP-->` / `<!--ifnot:CAP-->` for host **capabilities** — prefer these — and
`<!--only:FRONTEND-->` only for genuine identity (frontmatter, title, invocation prefix).
`validate_frontends()` rejects a frontend that misses a role, declares one outside the contract, or
names an unknown capability.

Watch out for `question`: the **route** `question` is a `fit.route` value and reads the same in both
frontends; only the *asking tool* becomes `{{ASK}}`.

Phases with objective logic (FIT, VERIFY, JUDGE) also live in `src/kata/*.py` — a behaviour change
there must accompany the source.

## Review rounds and the `Rn-m` markers

Comments across `src/`, `scripts/`, `eval/` and `phases/` cite findings like `R10-8` or
`R11-3` — finding *m* of review round *n*. They are the reason a guard exists, and they are
load-bearing: most of the odd-looking specificity in the fraud patterns is a false positive
some round reproduced. Read the marker before "simplifying" the code around it.

Rounds come in pairs of task files under `.kata/`, which is gitignored at the repo root
(`/.kata/`, anchored so `eval/scenarios/*/fixture/.kata/` stays tracked as fixture data):

- `code-review-round-N.yaml` — diagnosis only, `fit.route: question`, no code changes. Findings
  go in `question.findings`, each tagged `RN-m`, with severity and a reproduction.
- `fix-round-N.yaml` — the `code-loop` task that implements them.

Two habits that round 11 showed matter:

- **Reproduce before reporting.** A finding carries `[R]` (executed) or `[E]` (static). A
  hypothesis that did not reproduce is written down as a verified false alarm so the next
  round does not reopen it.
- **Prove a new test fails without its fix.** `eval/README.md` requires it for scenarios, and
  it applies to unit tests too: revert the fix, watch the test go red, restore. The suite is
  full of guards against *false positives*, and a test that passes in both states protects
  nothing.

## Testing conventions

- Unit tests mock `kata.verify._run` — never invoke real ruff/pytest inside the suite.
- Tests needing a real repository use the shared `repo_git` fixture (`tests/conftest.py`),
  not a private `git init` helper.
- `tests/test_skills_build.py` guards the generated frontends: it fails on drift from
  `phases/` and on an installable skill with no source (`make check-skills` catches only the
  first).
- Eval scenarios live in `eval/scenarios/<name>/` with `fixture/` (exactly one task YAML in
  `.kata/`) and `ground_truth.yaml`. The harness git-excludes `.kata/` by default; a scenario
  that needs the real environment — where the task file is visible to Git — sets
  `kata_visivel: true`. An optional `baseline/` gives the scenario a modification diff and a
  `base_commit`.

## Conventions (from AGENTS.md)

- `from __future__ import annotations` at the top of every module.
- Docstrings/comments in Portuguese (BR); identifiers (code) in English.
- Type hints on all functions; imports ordered stdlib → third-party → local, alphabetical per group.
- `snake_case` functions/variables, `PascalCase` classes.
- No `print()` in library code — only in direct CLI output. Use `logging` or `rich.console.Console`.
- Ruff: `line-length=100`, `target-version=py311`, rules `E/F/W/I/UP/B`.
- Coverage: `pyproject.toml` omits only `tests/*` and `__main__.py` — `cli.py` is measured, and
  `source` includes `build_skills`/`run_traps` so a regression in the skill builder or the trap
  harness drops the gate. Gate is `fail_under = 70`.
