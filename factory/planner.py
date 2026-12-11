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

CONTINUE = """
This repo already holds code from an earlier factory run (see `git log` and its files).
Extend that code; never rewrite or delete it. The new features.json lists ONLY the new
features SPEC.md asks for. You may update init.sh (keep what it already installs).
Every feature must change application code: never plan features that only add tests.
Check the code against SPEC.md first and plan only what it does not do yet."""

QA_REPORT = """
QA ran its acceptance tests (you cannot run them) against the current code. Each failure shows
the steps that led to it ("> " marks the failing line). The assertion message is a symptom:
read the steps before it to find the cause (stale UI state, timing, wrong data) in the code.
```
{failures}
```
Plan features that fix the application code behind these failures, plus anything else
SPEC.md asks for that the code does not do yet."""


def summarize_failures(log: str, max_lines: int = 80, context: int = 8) -> str:
    """A QA bug report from a pytest log: failing ids, assertion messages, and the few test
    steps just before each failing line (what led up to it). Not the whole test source."""
    lines = log.splitlines()
    keep: list[int] = []
    for i, ln in enumerate(lines):
        if ln.startswith(">"):
            j = i
            while j > 0 and i - j < context and lines[j - 1].strip() and not lines[j - 1].startswith(("_", "=")):
                j -= 1
            keep.extend(range(j, i + 1))
        elif ln.startswith(("FAILED ", "ERROR ", "E ")):
            keep.append(i)
    seen: set[int] = set()
    out = [lines[i] for i in keep if not (i in seen or seen.add(i))]
    return "\n".join(out[:max_lines])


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


def planner_model(spec_path: Path, cfg: dict) -> str:
    """Small specs don't need the bigger planner model (v0.9 cost cut)."""
    if len(spec_path.read_text()) < int(cfg.get("small_spec_chars", 0)):
        return cfg["model"]
    return cfg["planner_model"]


def overlaps(a: list[str], b: list[str]) -> bool:
    """True if two `touches` lists share a path ("*" = everything, "dir/" = a directory)."""
    for p in a:
        for q in b:
            if "*" in (p, q) or p == q:
                return True
            pd, qd = p.rstrip("/") + "/", q.rstrip("/") + "/"
            if q.startswith(pd) or p.startswith(qd):
                return True
    return False


def batch_features(features: list[dict], max_size: int) -> list[dict]:
    """Merge features whose `touches` overlap into one work unit (one generator session).

    Overlapping features can never run in parallel, so batching them only removes the fixed
    cost of extra sessions. features.json is unchanged: a batch lists its `members`. A merge
    that would create a dependency cycle between batches is skipped."""
    if max_size <= 1:
        return features
    groups: list[list[dict]] = []
    for f in features:
        for g in reversed(groups):
            if len(g) < max_size and any(overlaps(m["touches"], f["touches"]) for m in g):
                try:
                    _as_units(groups[:groups.index(g)] + [g + [f]] + groups[groups.index(g) + 1:],
                              features)
                except ValueError:
                    continue
                g.append(f)
                break
        else:
            groups.append([f])
    return _as_units(groups, features)


def _as_units(groups: list[list[dict]], features: list[dict]) -> list[dict]:
    unit_of = {m["id"]: "+".join(x["id"] for x in g) for g in groups for m in g}
    units = []
    for g in groups:
        uid = "+".join(m["id"] for m in g)
        if len(g) == 1:
            units.append({**g[0], "depends_on": sorted({unit_of[d] for d in g[0]["depends_on"]
                                                         if d in unit_of})})
            continue
        units.append({
            "id": uid,
            "title": "; ".join(m["title"] for m in g),
            "description": "Implement these features together, in order:\n" + "\n".join(
                f"- {m['id']} {m['title']}: {m['description']}" for m in g),
            "acceptance": [f"{m['id']}: {a}" for m in g for a in m.get("acceptance", [])],
            "depends_on": sorted({unit_of[d] for m in g for d in m["depends_on"]
                                  if d in unit_of and unit_of[d] != uid}),
            "touches": sorted({t for m in g for t in m["touches"]}),
            "members": [m["id"] for m in g],
        })
    return validate_features(units)


def plan(spec_path: Path, cfg: dict, token_budget: int,
         base: Path | None = None, failures: str = "") -> tuple[Path, AgentRun]:
    """With base (an earlier workspace repo), start from a clone of it instead of an empty repo.
    failures: summarized acceptance failures of base, handed to the planner as a QA report."""
    name = spec_path.parent.name
    workdir = ROOT / "workspace" / name
    if base is not None and base.resolve() == workdir.resolve():
        raise ValueError("--from must name a different workspace than this spec's own")
    if workdir.exists():
        shutil.rmtree(workdir)
    if base is None:
        workdir.mkdir(parents=True)
        git(workdir, "init", "-q")
    else:
        if not (base / ".git").exists():
            raise FileNotFoundError(f"--from workspace {base} is not a git repo")
        git(ROOT, "clone", "-q", str(base), str(workdir))
        git(workdir, "remote", "remove", "origin")
        for old in ("features.json", "progress.md"):   # the planner must write fresh ones
            (workdir / old).unlink(missing_ok=True)
    shutil.copy(spec_path, workdir / "SPEC.md")
    # Project lint config so results don't depend on the machine's user-level ruff config.
    (workdir / "ruff.toml").write_text('[lint]\nselect = ["E", "F"]\n')
    (workdir / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n.ruff_cache/\n.tmp/\n")

    prompt = PROMPT + (CONTINUE if base is not None else "")
    if base is not None and failures:
        prompt += QA_REPORT.format(failures=failures)
    run = run_agent(prompt, workdir, planner_model(spec_path, cfg),
                    cfg["max_turns_per_session"], token_budget, SYSTEM)

    validate_features(json.loads((workdir / "features.json").read_text()))
    for missing in ("progress.md", "init.sh"):
        if not (workdir / missing).exists():
            raise FileNotFoundError(f"planner did not create {missing}")

    git(workdir, "add", "-A")
    git(workdir, "commit", "-q", "-m", "chore: plan from SPEC.md")
    return workdir, run
