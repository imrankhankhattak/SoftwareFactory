"""Initializer: spec.md -> workspace repo with features.json, progress.md, init.sh."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from .common import ROOT, AgentRun, git, run_agent

SYSTEM = """You are the planner (initializer) of a software factory.
You do not write application code. You turn a spec into a plan that coding agents
will execute one feature at a time."""

PROMPT = """Read SPEC.md in the current directory. Create exactly these files:

1. features.json: a JSON list, in build order, of small features. Each item:
   {"id": "F1", "title": "...", "description": "...", "acceptance": ["..."], "done": false}
   Each feature must be buildable and testable in one short session (3-8 features total).
   The first feature sets up the project skeleton and a pytest test file.
2. progress.md: heading "# Progress", then one line per feature: "- [ ] F1 <title>".
3. init.sh: a bash script that prepares the environment (it may be a no-op echo).

Do not create any other files. Do not commit."""


def plan(spec_path: Path, cfg: dict, token_budget: int) -> tuple[Path, AgentRun]:
    name = spec_path.parent.name
    workdir = ROOT / "workspace" / name
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True)
    shutil.copy(spec_path, workdir / "SPEC.md")
    git(workdir, "init", "-q")
    # Project lint config so results don't depend on the machine's user-level ruff config.
    (workdir / "ruff.toml").write_text('[lint]\nselect = ["E", "F"]\n')
    (workdir / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n.ruff_cache/\n")

    run = run_agent(PROMPT, workdir, cfg["planner_model"], cfg["max_turns_per_session"],
                    token_budget, SYSTEM)

    features = json.loads((workdir / "features.json").read_text())  # fails loudly if invalid
    if not features or not all({"id", "title", "description"} <= f.keys() for f in features):
        raise ValueError("planner produced malformed features.json")
    for missing in ("progress.md", "init.sh"):
        if not (workdir / missing).exists():
            raise FileNotFoundError(f"planner did not create {missing}")

    git(workdir, "add", "-A")
    git(workdir, "commit", "-q", "-m", "chore: plan from SPEC.md")
    return workdir, run
