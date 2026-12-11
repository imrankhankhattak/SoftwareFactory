"""Evaluator: an agent reviews one feature's diff and behaviour against its acceptance criteria.

It runs only after the mechanical gate passes, and is read-only in intent; the orchestrator
discards any files it leaves behind.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .common import AgentRun, run_agent

TOOLS = ["Read", "Glob", "Grep", "Bash"]   # no Write/Edit; Bash is sandboxed

SCHEMA = {
    "type": "object",
    "properties": {
        "passed": {"type": "boolean"},
        "score": {"type": "integer", "minimum": 1, "maximum": 5},
        "issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["passed", "score", "issues"],
}

SYSTEM = """You are the evaluator in a software factory. You review; you never fix.
Be strict about the spec and the acceptance criteria, and lenient about style.
Do not modify, create or delete files except by running the app."""

PROMPT = """Review feature {id} in this repo.

Feature:
{feature}

Steps:
1. Read SPEC.md. Run `git diff {base}..HEAD` to see this feature's changes.
2. Run the app the way SPEC.md describes to check each acceptance criterion yourself.
   Run it in a scratch dir (`mktemp -d`), never in the repo root. Do not commit.
3. Check the tests actually exercise the acceptance criteria (not just trivially pass).
   Changing any test so its servers bind port 0 instead of $FACTORY_PORT or a fixed port is
   a factory rule: always allowed, even outside the feature's touches. Never flag it.

Score 1-5 (5 = fully meets spec). Set passed=true only if every acceptance criterion
holds and score >= {min_score}. List concrete, actionable issues (empty if none)."""


@dataclass
class Verdict:
    passed: bool
    score: int
    issues: list[str]
    run: AgentRun


def evaluate(feature: dict, base: str, workdir: Path, cfg: dict, token_budget: int,
             env: dict | None = None) -> Verdict:
    prompt = PROMPT.format(id=feature["id"], feature=json.dumps(feature, indent=2), base=base,
                           min_score=cfg["evaluator_min_score"])
    run = run_agent(prompt, workdir, cfg["evaluator_model"], cfg["max_turns_per_session"],
                    token_budget, SYSTEM, tools=TOOLS, output_schema=SCHEMA, env=env)
    out = run.structured if isinstance(run.structured, dict) else None
    if out is None:   # no verdict (budget hit or malformed): fail closed
        return Verdict(False, 0, [f"evaluator produced no verdict: {run.result[:200]}"], run)
    passed = bool(out["passed"]) and int(out["score"]) >= cfg["evaluator_min_score"]
    return Verdict(passed, int(out["score"]), list(out["issues"]), run)
