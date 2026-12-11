"""Generator: implements exactly one feature per session. The orchestrator commits it."""
from __future__ import annotations

import json
from pathlib import Path

from .common import AgentRun, run_agent

SYSTEM = """You are a coding agent in a software factory. You implement exactly ONE feature
per session and write tests for it. Python standard library unless SPEC.md says otherwise.
Other agents build other features in parallel. Never edit features.json or progress.md, never
run git commands that write (commit, checkout, reset, branch, update-ref): the factory commits
your work after the gate passes. Keep the code passing `ruff check .` and `pytest -q`."""

PROMPT = """Start by reading SPEC.md, progress.md, and running `git log --oneline -20`.
If init.sh exists, run `bash init.sh`. If the app needs a network port, use $FACTORY_PORT.
Servers started by tests bind port 0 (a free port from the OS), never $FACTORY_PORT or a
fixed number: one pytest session starts many servers, and a shared port collides.

Implement this feature (or batch of features), and nothing else:
{feature}

Add or update pytest tests that cover its acceptance criteria. Run `ruff check .` and
`pytest -q` and fix failures. Do not commit.
{feedback}"""


def implement(feature: dict, workdir: Path, cfg: dict, token_budget: int,
              feedback: str | None = None, env: dict | None = None) -> AgentRun:
    fb = ""
    if feedback:
        fb = ("\nA previous attempt was rejected. Fix these problems:\n"
              f"```\n{feedback[-3000:]}\n```")
    prompt = PROMPT.format(feature=json.dumps(feature, indent=2), feedback=fb)
    return run_agent(prompt, workdir, cfg["model"], cfg["max_turns_per_session"],
                     token_budget, SYSTEM, env=env)
