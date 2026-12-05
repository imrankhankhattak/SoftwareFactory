# Software Factory

A minimal, agent-driven software factory. You write a spec. The factory plans it into features, has Claude agents build each feature in parallel git worktrees, checks every feature with lint and tests, has a model review it against a rubric, and merges it into `main` through a serial merge queue, with optional human approval.

```
spec.md ─► Planner ─► features.json
                         │
          ┌──────────────┼──────────────┐      (parallel worktrees, feat/<id>)
          ▼              ▼              ▼
      Generator      Generator      Generator   one feature (or batch) per session
          │              │              │
         Gate           Gate           Gate     ruff + pytest, no LLM
          │              │              │
      Evaluator      Evaluator      Evaluator   rubric score ≥ min (skippable in auto mode)
          └──────────────┼──────────────┘
                         ▼
                   Merge queue                   rebase → re-gate → [human y/n] → fast-forward main
                         ▼
               Acceptance tests                  evals/<name>/tests/ on final main
                         ▼
          runs/<name>-<time>.json + TokenUsage.md
```

Any failure (gate, evaluator, merge conflict or human rejection) goes back to the generator as feedback, up to `max_retries_per_feature` attempts.

## Components

| File | Role |
|---|---|
| `factory/planner.py` | Turns `spec.md` into `features.json`, `progress.md` and `init.sh` |
| `factory/generator.py` | Agent session that implements one feature (it never commits) |
| `factory/gate.py` | Mechanical checks: lint + tests |
| `factory/evaluator.py` | Rubric review that returns a score and issues |
| `factory/orchestrator.py` | Scheduler: worktrees, merge queue, retries, token budget, human approval |
| `factory/baseline.py` | Single-agent run on the same spec, for cost comparison |
| `factory/usage.py` | Appends one row per run to `TokenUsage.md` |
| `factory/config.yaml` | All settings |
| `evals/<name>/` | A spec plus its acceptance tests |
| `workspace/` | The repos the factory builds (gitignored) |
| `AGENTS.md` | Rules every coding agent follows |
| `log.md` | Factory version history |

## Requirements

- Python 3.10+
- git
- Claude access for the [Claude Agent SDK](https://docs.claude.com/en/docs/agent-sdk/overview): either sign in to Claude Code (`claude` CLI) or set `ANTHROPIC_API_KEY`

## Quick start

```bash
git clone https://github.com/imrankhankhattak/SoftwareFactory.git
cd SoftwareFactory
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Build the sample todo CLI. You approve each merge at the terminal.
python -m factory.orchestrator evals/todo_cli/spec.md

# Same run, merges approved automatically
python -m factory.orchestrator evals/todo_cli/spec.md --yes

# Single-agent baseline, to compare cost against the factory
python -m factory.baseline evals/todo_cli/spec.md
```

At each merge-approval prompt you see the evaluator score and a diff summary:

| Key | Action |
|---|---|
| `y` | Merge |
| `n <comment>` | Reject; the comment goes back to the generator |
| `d` | Show the full diff |
| `q` | Stop the run |

**Output:**
- The built code is in `workspace/`.
- The run report is in `runs/<name>-<timestamp>.json`.
- A one-line cost summary is added to `TokenUsage.md`.
- The exit code is `0` only if every feature merged and the acceptance tests passed.

## Customization

### 1. Build your own project

1. Create `evals/<my_project>/spec.md`. Describe what to build, the exact commands or API and outputs, and constraints such as language, dependencies and file layout. Concrete, testable statements work best.
2. Add acceptance tests in `evals/<my_project>/tests/` (pytest). These decide whether the run passes, and agents are never allowed to edit them. See `evals/todo_cli/tests/` for an example.
3. Run:
   ```bash
   python -m factory.orchestrator evals/<my_project>/spec.md
   ```

### 2. Tune `factory/config.yaml`

| Key | Default | What it controls |
|---|---|---|
| `model` | `claude-sonnet-5-5` | Generator model, also used to plan small specs |
| `planner_model` | `claude-opus-5-5` | Planner model for larger specs |
| `evaluator_model` | `claude-sonnet-5-5` | Evaluator model |
| `small_spec_chars` | `3000` | Specs shorter than this are planned with `model` |
| `evaluator_mode` | `auto` | `always`, `auto` (skip when the gate passed and the diff is small) or `off` |
| `evaluator_min_score` | `4` | Minimum rubric score to pass |
| `evaluator_max_diff_lines` | `150` | Largest diff that `auto` mode may skip |
| `batch_max_features` | `4` | Features with overlapping `touches` are built together in one session |
| `max_retries_per_feature` | `3` | Attempts before a feature is given up |
| `max_turns_per_session` | `40` | Agent turn cap per session |
| `max_tokens_per_run` | `50000` | Input + output token budget, enforced live |
| `workers` | `2` | Parallel feature worktrees |
| `base_port` | `8100` | Worker *i* gets `FACTORY_PORT=base_port+i` |
| `require_human_merge` | `true` | Ask a human before each merge (`--yes` overrides) |
| `gate.lint` / `gate.test` | ruff / pytest | Gate commands; `{python}` is the factory's venv interpreter |

### 3. Use another language or toolchain

Change the gate commands, for example for a Node project:

```yaml
gate:
  lint: "npx eslint ."
  test: "npm test"
```

State the language in your spec, and make sure the acceptance tests can run the result (they can call any program through `subprocess`).

### 4. Change agent behavior

- Edit `AGENTS.md` to add rules every agent must follow. The factory's own rule is that every failure becomes a rule: add a lint rule, a test or a line in `AGENTS.md` instead of just retrying.
- Edit the prompts in `factory/planner.py`, `factory/generator.py` and `factory/evaluator.py` to change how features are planned, built and scored.

### 5. Track changes

Record every change to `factory/`, `evals/`, `config.yaml` or `AGENTS.md` in `log.md`. The latest `## vX.Y` heading there is used as the version in `TokenUsage.md`.

## Rules the factory enforces

- One feature (or batch) per agent session, and it stays inside its `touches`.
- Agents never write to git; the orchestrator commits `feat(<id>): <title>`.
- A feature is done only when the gate and evaluator pass and it merges cleanly onto `main`.
- Parallelism must never change the deliverable that the spec describes.
