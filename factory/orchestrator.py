"""Orchestrator: plan -> (generate -> gate, retry) per feature -> acceptance -> report.

Usage: python -m factory.orchestrator evals/todo_cli/spec.md
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .common import (
    ROOT,
    TOKEN_KEYS,
    fmt_pct,
    fmt_tokens,
    fresh_tokens,
    git,
    load_config,
)
from .evaluator import evaluate
from .gate import run_acceptance, run_gate
from .generator import implement
from .planner import plan


def log(msg: str) -> None:
    print(f"[factory {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sh_clean(workdir: Path) -> None:
    git(workdir, "checkout", "--", ".")
    git(workdir, "clean", "-fdq")


def mark_done(workdir: Path, fid: str) -> None:
    fpath = workdir / "features.json"
    features = json.loads(fpath.read_text())
    for f in features:
        if f["id"] == fid:
            f["done"] = True
    fpath.write_text(json.dumps(features, indent=2) + "\n")
    progress = workdir / "progress.md"
    lines = progress.read_text().splitlines()
    progress.write_text("\n".join(
        ln.replace("- [ ]", "- [x]", 1) if ln.startswith(f"- [ ] {fid} ") else ln
        for ln in lines) + "\n")
    git(workdir, "add", "-A")
    git(workdir, "commit", "-q", "--allow-empty", "-m", f"chore({fid}): gate passed")


def note_blocker(workdir: Path, fid: str, gate_log: str) -> None:
    with (workdir / "progress.md").open("a") as fh:
        fh.write(f"\n## BLOCKED on {fid}\n```\n{gate_log[-2000:]}\n```\n")
    git(workdir, "add", "-A")
    git(workdir, "commit", "-q", "-m", f"chore({fid}): blocked after retries")


def main(spec: str) -> int:
    cfg = load_config()
    spec_path = (ROOT / spec).resolve() if not Path(spec).is_absolute() else Path(spec)
    eval_dir = spec_path.parent
    budget = int(cfg["max_tokens_per_run"])
    report: dict = {"spec": str(spec_path.relative_to(ROOT)), "started": time.time(),
                    "features": [], "cost_usd": 0.0,
                    "tokens": dict.fromkeys(TOKEN_KEYS, 0),
                    "weekly_util_start": None, "weekly_util_end": None}

    def account(run) -> None:
        report["cost_usd"] += run.cost_usd
        for key in TOKEN_KEYS:
            report["tokens"][key] += run.tokens.get(key, 0)
        if run.weekly_util is not None:
            if report["weekly_util_start"] is None:
                report["weekly_util_start"] = run.weekly_util
            report["weekly_util_end"] = run.weekly_util

    def weekly() -> str:
        return f"weekly {fmt_pct(report['weekly_util_end'])}"

    def remaining() -> int:
        return budget - fresh_tokens(report["tokens"])

    log(f"planning {spec_path.name}")
    workdir, prun = plan(spec_path, cfg, remaining())
    account(prun)
    if prun.budget_hit:
        raise SystemExit(f"planner hit the token budget ({budget}); raise max_tokens_per_run")
    features = json.loads((workdir / "features.json").read_text())
    log(f"planned {len(features)} features (tokens {fmt_tokens(prun.tokens)}, {weekly()})")

    status = "complete"
    for feat in features:
        entry = {"id": feat["id"], "attempts": 0, "passed": False, "cost_usd": 0.0}
        report["features"].append(entry)
        feedback = None
        feature_base = git(workdir, "rev-parse", "HEAD")   # evaluator diffs the whole feature
        while entry["attempts"] < cfg["max_retries_per_feature"]:
            if remaining() <= 0:
                status = "budget_exhausted"
                break
            entry["attempts"] += 1
            log(f"{feat['id']} attempt {entry['attempts']}: {feat['title']}")
            run = implement(feat, workdir, cfg, remaining(), feedback)
            entry["cost_usd"] += run.cost_usd
            entry.setdefault("tokens", []).append(run.tokens)
            entry.setdefault("generator_denials", []).append(run.denials)
            account(run)
            if run.budget_hit:
                status = "budget_exhausted"
                log(f"{feat['id']} stopped: token budget {budget} reached")
                break
            gate = run_gate(workdir, cfg)
            subjects = git(workdir, "log", "--format=%s", f"{feature_base}..HEAD")
            committed = f"feat({feat['id']})" in subjects   # once per feature, not per attempt
            if not committed:   # rule from v0.2 run: generator must commit its own work
                gate.passed = False
                gate.log += (f"\n== commit: FAIL ==\nNo commit with message "
                             f"'feat({feat['id']}): ...' was made. Commit your work.")
            entry.setdefault("gate_logs", []).append(gate.log[-1500:])
            entry.setdefault("agent_committed", []).append(committed)
            log(f"{feat['id']} gate {'PASS' if gate.passed else 'FAIL'} "
                f"(turns={run.turns}, tokens {fmt_tokens(run.tokens)}, "
                f"budget left {max(remaining(), 0)}, {weekly()})")
            if not gate.passed:
                feedback = gate.log
                continue
            if remaining() <= 0:
                status = "budget_exhausted"
                break
            head_eval = git(workdir, "rev-parse", "HEAD")
            verdict = evaluate(feat, feature_base, workdir, cfg, remaining())
            account(verdict.run)
            git(workdir, "reset", "-q", "--hard", head_eval)   # evaluator must not change history
            sh_clean(workdir)   # discard anything the evaluator left behind
            entry.setdefault("evaluations", []).append(
                {"passed": verdict.passed, "score": verdict.score, "issues": verdict.issues,
                 "tokens": verdict.run.tokens, "bash_calls": verdict.run.bash_calls,
                 "denials": verdict.run.denials})
            log(f"{feat['id']} eval {'PASS' if verdict.passed else 'FAIL'} score={verdict.score} "
                f"ran={len(verdict.run.bash_calls)} denied={verdict.run.denials} "
                f"(tokens {fmt_tokens(verdict.run.tokens)}, budget left {max(remaining(), 0)}, "
                f"{weekly()})")
            if verdict.run.budget_hit:
                status = "budget_exhausted"
                break
            if verdict.passed:
                entry["passed"] = True
                mark_done(workdir, feat["id"])
                break
            feedback = "Evaluator rejected the feature. Issues:\n- " + "\n- ".join(verdict.issues)
        if not entry["passed"]:
            if status == "complete":
                status = "blocked"
                note_blocker(workdir, feat["id"], feedback or "")
            break

    acc = run_acceptance(eval_dir, workdir)
    report.update(status=status, acceptance_passed=acc.passed, acceptance_log=acc.log[-3000:],
                  seconds=round(time.time() - report["started"]),
                  commits=git(workdir, "rev-list", "--count", "HEAD"))
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    out = runs / f"{eval_dir.name}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(report, indent=2))
    ws, we = report["weekly_util_start"], report["weekly_util_end"]
    used = "n/a" if ws is None or we is None else f"+{(we - ws) * 100:.0f}% ({fmt_pct(ws)} -> {fmt_pct(we)})"
    log(f"status={status} acceptance={'PASS' if acc.passed else 'FAIL'} "
        f"time={report['seconds']}s report={out.relative_to(ROOT)}")
    log(f"total tokens {fmt_tokens(report['tokens'])}; weekly limit used {used}")
    return 0 if status == "complete" and acc.passed else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
