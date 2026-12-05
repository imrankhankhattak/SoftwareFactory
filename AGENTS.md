# AGENTS.md — map for agents working in this repo

Keep this file short (<100 lines). It is a map, not a manual.

## What this repo is
A minimal software factory: spec in -> planned features -> agent-built code -> gated -> evaluated -> merged.

## Layout
- `factory/planner.py`    spec.md -> features.json, progress.md, init.sh (initializer)
- `factory/generator.py`  implements ONE feature per session, commits to git
- `factory/gate.py`       mechanical checks (lint + tests). No LLM.
- `factory/evaluator.py`  rubric review of a feature; returns structured feedback
- `factory/orchestrator.py` loop, retries, workers, budget caps
- `factory/config.yaml`   model, retries, budget, workers
- `evals/<name>/spec.md`  sample specs; `evals/<name>/tests/` acceptance tests
- `workspace/`            target repos the factory builds (gitignored)
- `notes/concepts.md`     learning notes from primary sources
- `log.md`                factory version history

## Rules for coding agents
1. Work on exactly one feature from `features.json` per session.
2. Start every session by reading `progress.md` and `git log --oneline -20`.
3. Never edit acceptance tests in `evals/*/tests/`.
4. A feature is done only when the gate passes. Then update `progress.md` and commit.
5. Small commits, message format: `feat(<feature-id>): <summary>`.
6. If blocked after the retry limit, write the blocker in `progress.md` and stop.

## Every failure becomes a rule
When the factory fails, add a lint rule, a test, or a line here. Do not just retry.

## Changelog
Any change to `factory/`, `evals/`, `config.yaml` or this file must add an entry to `log.md` in the same commit.
