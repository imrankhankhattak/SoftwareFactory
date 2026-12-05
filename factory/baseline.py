"""Baseline: one plain coding agent builds the whole spec in one session (plan step 6a).

No planner, no evaluator, no worktrees, no human merge. Same model, same gate, same hidden
acceptance tests and same TokenUsage.md row as the factory, so the two can be compared.

    python -m factory.baseline evals/todo_cli/spec.md
"""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

from .common import ROOT, fmt_tokens, git, load_config, run_agent
from .gate import run_acceptance, run_gate
from .usage import append_usage

SYSTEM = """You are a coding agent. Build the application described in SPEC.md and write pytest
tests for it. Python standard library unless SPEC.md says otherwise. Do not run git commands
that write. Keep the code passing `ruff check .` and `pytest -q`."""

PROMPT = """Read SPEC.md and implement all of it. Add pytest tests covering its acceptance
criteria. Run `ruff check .` and `pytest -q` and fix failures until both pass."""


def main(spec: str) -> int:
    cfg = load_config()
    spec_path = (ROOT / spec).resolve() if not Path(spec).is_absolute() else Path(spec)
    name = spec_path.parent.name
    workdir = ROOT / "workspace" / f"{name}.baseline"
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True)
    shutil.copy(spec_path, workdir / "SPEC.md")
    # Same workspace setup as planner.py, so lint results match the factory's.
    (workdir / "ruff.toml").write_text('[lint]\nselect = ["E", "F"]\n')
    (workdir / ".gitignore").write_text("__pycache__/\n*.pyc\n.pytest_cache/\n.ruff_cache/\n.tmp/\n")
    git(workdir, "init", "-q")

    started = time.time()
    print(f"[baseline] building {name} with {cfg['model']} in one session", flush=True)
    run = run_agent(PROMPT, workdir, cfg["model"], cfg["max_turns_per_session"],
                    cfg["max_tokens_per_run"], SYSTEM)
    gate = run_gate(workdir, cfg)
    acc = run_acceptance(spec_path.parent, workdir)
    status = ("budget_exhausted" if run.budget_hit
              else "complete" if run.ok and gate.passed else "blocked")
    report = {
        "spec": str(spec_path.relative_to(ROOT)), "factory_version": "baseline",
        "workers": 1, "status": status, "turns": run.turns, "cost_usd": run.cost_usd,
        "tokens": run.tokens, "weekly_util_start": None, "weekly_util_end": run.weekly_util,
        # One "feature" = the whole spec, so the Features column reads 1/1 or 0/1.
        "features": [{"id": "ALL", "passed": gate.passed, "gate_log": gate.log[-3000:]}],
        "acceptance_passed": acc.passed, "acceptance_log": acc.log[-3000:],
        "seconds": round(time.time() - started), "result": run.result[-2000:],
    }
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    out = runs / f"{name}-baseline-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(report, indent=2))
    append_usage(report, out, note=f"single agent, 1 session, {run.turns} turns")
    print(f"[baseline] status={status} gate={'PASS' if gate.passed else 'FAIL'} "
          f"acceptance={'PASS' if acc.passed else 'FAIL'} time={report['seconds']}s "
          f"turns={run.turns} tokens {fmt_tokens(run.tokens)} report={out.relative_to(ROOT)}",
          flush=True)
    return 0 if status == "complete" and acc.passed else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
