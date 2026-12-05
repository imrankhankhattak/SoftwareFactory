"""Generator: implements exactly one feature per session and commits it."""
from __future__ import annotations

import json
from pathlib import Path

from .common import AgentRun, run_agent

SYSTEM = """You are a coding agent in a software factory. You implement exactly ONE feature
per session, write tests for it, and commit. Python standard library unless SPEC.md says otherwise.
Never edit features.json. Keep the code passing `ruff check .` and `pytest -q`."""

PROMPT = """Start by reading SPEC.md, progress.md, and running `git log --oneline -20`.

Implement this feature, and only this feature:
{feature}

Add or update pytest tests that cover its acceptance criteria. Run `ruff check .` and
`pytest -q` and fix failures. Then commit with message: feat({id}): <summary>.
{feedback}"""


def implement(feature: dict, workdir: Path, cfg: dict, token_budget: int,
              feedback: str | None = None) -> AgentRun:
    fb = ""
    if feedback:
        fb = ("\nA previous attempt was rejected. Fix these problems:\n"
              f"```\n{feedback[-3000:]}\n```")
    prompt = PROMPT.format(feature=json.dumps(feature, indent=2), id=feature["id"], feedback=fb)
    return run_agent(prompt, workdir, cfg["model"], cfg["max_turns_per_session"],
                     token_budget, SYSTEM)
