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
   {"id": "F1", "title": "...", "description": "...", "acceptance": ["..."],
    "depends_on": ["..."], "touches": ["..."], "done": false}
   Each feature must be buildable and testable in one short session (3-8 features total).
   The first feature sets up the project skeleton and a pytest test file.
   Features are built IN PARALLEL by separate agents once their depends_on are merged, and
   two features that share a path in "touches" never run at the same time. So:
   - depends_on: ids of features whose code this one needs (truthful, but minimal).
   - touches: every file this feature will create or modify (relative paths; a trailing
     "/" means a whole directory). Prefer designs where features touch different files.
   - Parallelism must NEVER change the deliverable SPEC.md describes. If the spec names one
     file (e.g. "`todo.py`"), the whole app lives in that file: features that share it list
     it in touches and simply run one after another.
2. progress.md: heading "# Progress", then one line per feature: "- [ ] F1 <title>".
3. init.sh: a bash script that prepares the environment (it may be a no-op echo).

Do not create any other files. Do not commit."""


def validate_features(features: list) -> list:
    """Check features.json and fill defaults. Raises ValueError when the plan is unusable.

    Old plans without depends_on/touches run sequentially (each depends on the previous one,
    and "*" touches everything), so they never run in parallel by accident."""
    if not isinstance(features, list) or not features:
        raise ValueError("features.json must be a non-empty list")
    ids = [f.get("id") for f in features]
    if len(set(ids)) != len(ids):
        raise ValueError(f"duplicate feature ids: {ids}")
    for i, f in enumerate(features):
        if not {"id", "title", "description"} <= f.keys():
            raise ValueError(f"feature {i} lacks id/title/description")
        f.setdefault("depends_on", [ids[i - 1]] if i else [])
        f.setdefault("touches", ["*"])
        unknown = set(f["depends_on"]) - set(ids)
        if unknown or f["id"] in f["depends_on"]:
            raise ValueError(f"{f['id']}: bad depends_on {f['depends_on']}")
        if not all(isinstance(p, str) and p for p in f["touches"]):
            raise ValueError(f"{f['id']}: touches must be non-empty path strings")
    deps = {f["id"]: set(f["depends_on"]) for f in features}
    while deps:   # Kahn's algorithm: peel off features with no unmet deps
        ready = [k for k, v in deps.items() if not v]
        if not ready:
            raise ValueError(f"dependency cycle among {sorted(deps)}")
        for k in ready:
            del deps[k]
        for v in deps.values():
            v.difference_update(ready)
    return features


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
    (workdir / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n.ruff_cache/\n.tmp/\n")

    run = run_agent(PROMPT, workdir, cfg["planner_model"], cfg["max_turns_per_session"],
                    token_budget, SYSTEM)

    validate_features(json.loads((workdir / "features.json").read_text()))
    for missing in ("progress.md", "init.sh"):
        if not (workdir / missing).exists():
            raise FileNotFoundError(f"planner did not create {missing}")

    git(workdir, "add", "-A")
    git(workdir, "commit", "-q", "-m", "chore: plan from SPEC.md")
    return workdir, run
