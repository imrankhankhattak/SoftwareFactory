"""Gate: mechanical checks only, no LLM. A feature cannot pass without it."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .common import PYTHON, sh


@dataclass
class GateResult:
    passed: bool
    log: str


def run_gate(workdir: Path, cfg: dict) -> GateResult:
    logs, passed = [], True
    for name, cmd in cfg["gate"].items():
        r = sh(cmd.format(python=PYTHON), workdir)
        ok = r.returncode == 0
        passed &= ok
        logs.append(f"== {name}: {'PASS' if ok else 'FAIL'} ==\n{r.stdout}{r.stderr}".rstrip())
    return GateResult(passed, "\n".join(logs))


def run_acceptance(eval_dir: Path, workdir: Path) -> GateResult:
    """Hidden acceptance tests from evals/<name>/tests, run against the built app."""
    tests = eval_dir / "tests"
    if not tests.exists():
        return GateResult(True, "no acceptance tests")
    r = sh(f"{PYTHON} -m pytest -q {tests}", workdir, env={"FACTORY_APP_DIR": str(workdir)})
    return GateResult(r.returncode == 0, r.stdout + r.stderr)
