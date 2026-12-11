# AGENTS.md — map for agents working in this repo

Keep this file short (<100 lines). It is a map, not a manual.

## What this repo is
A minimal software factory: spec in -> planned features -> agent-built code -> gated -> evaluated -> merged.

## Layout
- `factory/planner.py`    spec.md -> features.json, progress.md, init.sh (initializer)
- `factory/generator.py`  implements ONE feature per session, commits to git
- `factory/gate.py`       mechanical checks (lint + tests). No LLM.
- `factory/evaluator.py`  rubric review of a feature; returns structured feedback
- `factory/orchestrator.py` scheduler: parallel worktrees, serial merge queue, retries, budget
- `factory/usage.py`       appends one row per run to `TokenUsage.md`
- `factory/baseline.py`    single-agent baseline on the same spec, for cost comparison
- `factory/config.yaml`   model, retries, budget, workers, evaluator mode, batching
- `evals/<name>/spec.md`  sample specs; `evals/<name>/tests/` acceptance tests
- `workspace/`            target repos the factory builds (gitignored)
- `notes/concepts.md`     learning notes from primary sources
- `notes/postmortem-*.md` postmortem inputs (e.g. factory vs. baseline token cost)
- `log.md`                factory version history

## Rules for coding agents
1. Work on exactly one feature from `features.json` per session.
2. Start every session by reading `progress.md` and `git log --oneline -20`.
3. Never edit acceptance tests in `evals/*/tests/`.
4. A feature is done only when gate + evaluator pass and it merges cleanly onto main.
5. Agents never commit or run git commands that write; the orchestrator commits `feat(<id>): <title>` and owns `features.json`/`progress.md`.
6. Features may run in parallel: stay inside your feature's `touches`; use `$FACTORY_PORT` for any port the app serves. Servers started by tests bind port 0, never `$FACTORY_PORT` or a fixed port.
7. Parallelism must never change the deliverable SPEC.md describes.
8. With `require_human_merge`, a human approves every merge; a rejection comment is feedback to act on, like evaluator issues.

## Every failure becomes a rule
When the factory fails, add a lint rule, a test, or a line here. Do not just retry.

## Changelog
Any change to `factory/`, `evals/`, `config.yaml` or this file must add an entry to `log.md` in the same commit.
