"""Orchestrator: plan -> features in parallel git worktrees -> serial merge queue -> acceptance.

Each feature runs in its own worktree on branch feat/<id>: generate -> gate -> commit -> evaluate.
Agents never commit; the orchestrator does. A passed branch enters the merge queue (one at a
time): rebase onto main, re-run the gate, fast-forward main. Conflicts and post-rebase gate
failures go back to the generator as feedback. With require_human_merge, a human approves each
merge at a terminal prompt (serial, inside the merge lock); --yes approves automatically.

Usage: python -m factory.orchestrator evals/todo_cli/spec.md [--yes] [--from <workspace_name>]
--from starts from a copy of workspace/<workspace_name> (an earlier run) instead of an empty repo.
"""
from __future__ import annotations

import json
import shutil
import sys
import threading
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from .common import (
    ROOT,
    TOKEN_KEYS,
    fmt_pct,
    fmt_tokens,
    fresh_tokens,
    git,
    load_config,
    sh,
)
from .evaluator import evaluate
from .gate import GateResult, run_acceptance, run_gate
from .generator import implement
from .planner import (
    batch_features,
    overlaps,
    plan,
    planner_model,
    summarize_failures,
    validate_features,
)
from .usage import append_usage, factory_version

OWNED = ("features.json", "progress.md")   # only the orchestrator changes these, on main


def log(msg: str) -> None:
    print(f"[factory {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sh_clean(workdir: Path) -> None:
    git(workdir, "checkout", "--", ".")
    git(workdir, "clean", "-fdq")


def mark_done(workdir: Path, fid: str) -> None:
    fpath = workdir / "features.json"
    features = json.loads(fpath.read_text())
    ids = fid.split("+")   # a batch "F2+F3" marks every member done
    for f in features:
        if f["id"] in ids:
            f["done"] = True
    fpath.write_text(json.dumps(features, indent=2) + "\n")
    progress = workdir / "progress.md"
    lines = progress.read_text().splitlines()
    progress.write_text("\n".join(
        ln.replace("- [ ]", "- [x]", 1)
        if any(ln.startswith(f"- [ ] {i} ") for i in ids) else ln
        for ln in lines) + "\n")
    git(workdir, "add", "-A")
    git(workdir, "commit", "-q", "--allow-empty", "-m", f"chore({fid}): merged")


def note_blocker(workdir: Path, fid: str, reason: str) -> None:
    with (workdir / "progress.md").open("a") as fh:
        fh.write(f"\n## BLOCKED on {fid}\n```\n{reason[-2000:]}\n```\n")
    git(workdir, "add", "-A")
    git(workdir, "commit", "-q", "-m", f"chore({fid}): blocked")


class Factory:
    def __init__(self, cfg: dict, spec_path: Path, auto_merge: bool = False,
                 base: Path | None = None):
        self.cfg = cfg
        self.base = base
        self.human_merge = bool(cfg.get("require_human_merge")) and not auto_merge
        self.budget = int(cfg["max_tokens_per_run"])
        self.lock = threading.Lock()         # report + budget
        self.merge_lock = threading.Lock()   # main branch: worktree add, merge, mark_done
        self.active = 0
        self.stop: str | None = None         # set to "budget_exhausted" to stop scheduling
        self.report: dict = {"spec": str(spec_path.relative_to(ROOT)), "started": time.time(),
                             "factory_version": factory_version(),
                             "workers": int(cfg.get("workers", 1)), "features": [],
                             "from": base.name if base else None,
                             "cost_usd": 0.0, "tokens": dict.fromkeys(TOKEN_KEYS, 0),
                             "weekly_util_start": None, "weekly_util_end": None,
                             "human_wait_seconds": 0.0}
        self.main: Path = Path()
        self.main_branch = ""
        self.main_sha = ""   # authoritative tip of main; only the orchestrator moves it
        self.wt_root = ROOT / "workspace" / f"{spec_path.parent.name}.worktrees"

    # ---- budget ---------------------------------------------------------------
    def account(self, run) -> None:
        with self.lock:
            self.report["cost_usd"] += run.cost_usd
            for key in TOKEN_KEYS:
                self.report["tokens"][key] += run.tokens.get(key, 0)
            if run.weekly_util is not None:
                if self.report["weekly_util_start"] is None:
                    self.report["weekly_util_start"] = run.weekly_util
                self.report["weekly_util_end"] = run.weekly_util

    def remaining(self) -> int:
        with self.lock:
            return self.budget - fresh_tokens(self.report["tokens"])

    def share(self) -> int:
        """Per-session cap: remaining budget split across running workers, so the run can
        overshoot by at most about one reply per worker."""
        return max(self.remaining() // max(self.active, 1), 0)

    def status_line(self) -> str:
        return (f"budget left {max(self.remaining(), 0)}, "
                f"weekly {fmt_pct(self.report['weekly_util_end'])}")

    # ---- git guard --------------------------------------------------------------
    def guard_refs(self, wt: Path, branch: str) -> str:
        """Agents can write the shared .git from a worktree (the sandbox allows it), so check
        that main is where the orchestrator left it and the worktree is still on its branch.
        Restore and report. (v0.7 run 1: comparing with a pre-session snapshot flagged other
        workers' legitimate merges and rolled them back.)"""
        problems = []
        with self.merge_lock:
            now = git(self.main, "rev-parse", self.main_branch)
            if now != self.main_sha:
                git(self.main, "update-ref", f"refs/heads/{self.main_branch}", self.main_sha)
                git(self.main, "reset", "-q", "--hard")   # resync main's working tree
                problems.append(f"{self.main_branch} was moved "
                                f"({self.main_sha[:7]} -> {now[:7]})")
        head = sh("git symbolic-ref -q --short HEAD", wt).stdout.strip()
        if head != branch:
            problems.append(f"worktree left branch {branch} (now '{head or 'detached'}')")
            sh(f"git checkout -q -f {branch}", wt)
        return "; ".join(problems)

    # ---- one feature ------------------------------------------------------------
    def commit_if_green(self, feat: dict, wt: Path) -> GateResult:
        base = git(wt, "merge-base", self.main_branch, "HEAD")
        git(wt, "checkout", base, "--", *OWNED)   # agents must not change orchestrator files
        gate = run_gate(wt, self.cfg)
        if not gate.passed:
            return gate
        if git(wt, "status", "--porcelain"):
            git(wt, "add", "-A")
            git(wt, "commit", "-q", "-m", f"feat({feat['id']}): {feat['title']}")
        if not git(wt, "log", "--oneline", f"{self.main_branch}..HEAD"):
            return GateResult(False, gate.log + "\n== changes: FAIL ==\nNo code was changed.")
        return gate

    def approve(self, feat: dict, verdict, wt: Path) -> str | None:
        """Ask the human (caller holds merge_lock). None = approved, else rejection feedback.
        'q' sets self.stop and returns a reason."""
        base = self.main_branch
        print(f"\n===== MERGE APPROVAL: {feat['id']} — {feat['title']} =====", flush=True)
        if verdict is None:
            print("evaluator skipped (evaluator_mode, small diff)")
        else:
            print(f"evaluator score={verdict.score}"
                  + "".join(f"\n  - {i}" for i in verdict.issues))
        print(sh(f"git diff --stat {base}...HEAD", wt).stdout.rstrip())
        t0 = time.time()
        try:
            while True:
                print("[y] merge  [n <comment>] reject  [d] full diff  [q] stop run > ",
                      end="", flush=True)
                ans = sys.stdin.readline()
                if not ans:                       # EOF: nobody to ask
                    self.stop = "human_stopped"
                    return "stdin closed at approval prompt"
                cmd, _, comment = ans.strip().partition(" ")
                cmd = cmd.lower()
                if cmd == "y":
                    return None
                if cmd == "d":
                    print(sh(f"git diff {base}...HEAD", wt).stdout)
                elif cmd == "n":
                    return "A human reviewer rejected the merge. " + (
                        f"Comment: {comment.strip()}" if comment.strip() else "No comment given.")
                elif cmd == "q":
                    self.stop = "human_stopped"
                    return "human stopped the run at the approval prompt"
        finally:
            with self.lock:
                self.report["human_wait_seconds"] = round(
                    self.report["human_wait_seconds"] + time.time() - t0, 1)

    def merge(self, feat: dict, wt: Path, branch: str, verdict=None) -> str | None:
        """Merge queue step. Returns None on success, else feedback for the generator."""
        with self.merge_lock:
            if self.stop == "human_stopped":
                return "human stopped the run before this merge"
            if sh(f"git rebase -q {self.main_branch}", wt).returncode != 0:
                diff = sh(f"git diff {self.main_branch}...HEAD", wt).stdout
                sh("git rebase --abort", wt)
                git(wt, "reset", "-q", "--hard", self.main_branch)
                return ("Your work conflicted with features merged meanwhile, so it was reset "
                        "to the latest main. Re-apply your change on top of the current code. "
                        f"Your previous diff:\n{diff[:2500]}")
            gate = run_gate(wt, self.cfg)
            if not gate.passed:
                return "After rebasing onto the latest main the gate failed:\n" + gate.log
            if self.human_merge:
                rejection = self.approve(feat, verdict, wt)
                if rejection:
                    return rejection
            git(self.main, "merge", "-q", "--ff-only", branch)
            mark_done(self.main, feat["id"])
            self.main_sha = git(self.main, "rev-parse", "HEAD")
            return None

    def run_feature(self, feat: dict, port: int) -> dict:
        fid, cfg = feat["id"], self.cfg
        entry: dict = {"id": fid, "members": feat.get("members", [fid]), "attempts": 0,
                       "passed": False, "cost_usd": 0.0, "port": port}
        with self.lock:
            self.report["features"].append(entry)
        wt, branch = self.wt_root / fid, f"feat/{fid}"
        env = {"FACTORY_PORT": str(port)}
        feedback = None
        try:
            with self.merge_lock:
                git(self.main, "worktree", "add", "-q", "-b", branch, str(wt), self.main_branch)
            while entry["attempts"] < cfg["max_retries_per_feature"]:
                if self.stop or self.remaining() <= 0:
                    self.stop = "budget_exhausted"
                    break
                entry["attempts"] += 1
                log(f"{fid} attempt {entry['attempts']}: {feat['title']} (port {port})")
                run = implement(feat, wt, cfg, self.share(), feedback, env)
                self.account(run)
                entry["cost_usd"] += run.cost_usd
                entry.setdefault("tokens", []).append(run.tokens)
                entry.setdefault("generator_denials", []).append(run.denials)
                if not run.ok:
                    entry.setdefault("generator_errors", []).append(run.result[-500:])
                if not fresh_tokens(run.tokens):   # session never ran: not the agent's fault
                    entry["error"] = f"agent session produced no tokens: {run.result[-500:]}"
                    feedback = entry["error"]
                    log(f"{fid} ERROR: {entry['error']}")
                    break
                violation = self.guard_refs(wt, branch)
                entry.setdefault("ref_violations", []).append(violation)
                if run.budget_hit:
                    self.stop = "budget_exhausted"
                    log(f"{fid} stopped: token budget {self.budget} reached")
                    break
                gate = self.commit_if_green(feat, wt)
                if violation:
                    gate = GateResult(False, gate.log + f"\n== git refs: FAIL ==\n{violation}. "
                                      "Never run git commands that write.")
                entry.setdefault("gate_logs", []).append(gate.log[-1500:])
                log(f"{fid} gate {'PASS' if gate.passed else 'FAIL'} (turns={run.turns}, "
                    f"tokens {fmt_tokens(run.tokens)}, {self.status_line()})")
                if not gate.passed:
                    feedback = gate.log
                    continue
                if self.remaining() <= 0:
                    self.stop = "budget_exhausted"
                    break
                head = git(wt, "rev-parse", "HEAD")
                base = git(wt, "merge-base", self.main_branch, "HEAD")
                skip = self.skip_evaluator(wt, base)
                if skip:
                    entry.setdefault("evaluations", []).append({"skipped": skip})
                    log(f"{fid} eval SKIPPED: {skip}")
                    feedback = self.merge(feat, wt, branch, None)
                    entry.setdefault("merges", []).append(feedback or "merged")
                    if self.stop == "human_stopped":
                        break
                    if feedback is None:
                        entry["approved_by"] = "human" if self.human_merge else "auto"
                        entry["passed"] = True
                        log(f"{fid} MERGED into {self.main_branch}")
                        break
                    log(f"{fid} merge FAIL: {feedback.splitlines()[0][:100]}")
                    continue
                verdict = evaluate(feat, base, wt, cfg, self.share(), env)
                self.account(verdict.run)
                self.guard_refs(wt, branch)
                git(wt, "reset", "-q", "--hard", head)   # evaluator must not change history
                sh_clean(wt)                             # discard anything it left behind
                entry.setdefault("evaluations", []).append(
                    {"passed": verdict.passed, "score": verdict.score, "issues": verdict.issues,
                     "tokens": verdict.run.tokens, "bash_calls": verdict.run.bash_calls,
                     "denials": verdict.run.denials})
                log(f"{fid} eval {'PASS' if verdict.passed else 'FAIL'} score={verdict.score} "
                    f"ran={len(verdict.run.bash_calls)} denied={verdict.run.denials} "
                    f"(tokens {fmt_tokens(verdict.run.tokens)}, {self.status_line()})")
                if verdict.run.budget_hit:
                    self.stop = "budget_exhausted"
                    break
                if not verdict.passed:
                    feedback = ("Evaluator rejected the feature. Issues:\n- "
                                + "\n- ".join(verdict.issues))
                    continue
                feedback = self.merge(feat, wt, branch, verdict)
                entry.setdefault("merges", []).append(feedback or "merged")
                if self.stop == "human_stopped":
                    break
                if feedback is None:
                    entry["approved_by"] = "human" if self.human_merge else "auto"
                    entry["passed"] = True
                    log(f"{fid} MERGED into {self.main_branch}")
                    break
                log(f"{fid} merge FAIL: {feedback.splitlines()[0][:100]}")
        except Exception:  # noqa: BLE001 -- one broken feature must not crash other workers
            feedback = traceback.format_exc()
            entry["error"] = feedback[-1500:]
            log(f"{fid} ERROR: {feedback.strip().splitlines()[-1]}")
        finally:
            if not entry["passed"] and not self.stop:
                with self.merge_lock:
                    note_blocker(self.main, fid, feedback or "")
                    self.main_sha = git(self.main, "rev-parse", "HEAD")
            if wt.exists():
                sh(f"git worktree remove --force {wt}", self.main)
            if entry["passed"]:   # unmerged branches are kept for inspection
                sh(f"git branch -q -D {branch}", self.main)
        return entry

    def skip_evaluator(self, wt: Path, base: str) -> str | None:
        """Reason to skip the evaluator, or None to run it (evaluator_mode: always|auto|off)."""
        mode = self.cfg.get("evaluator_mode", "always")
        if mode == "off":
            return "evaluator_mode=off"
        if mode != "auto":
            return None
        lines = 0
        for row in git(wt, "diff", "--numstat", f"{base}..HEAD").splitlines():
            added, deleted, _ = row.split("\t", 2)
            lines += int(added) + int(deleted) if added != "-" else 0
        limit = int(self.cfg.get("evaluator_max_diff_lines", 0))
        return f"gate passed, diff {lines} <= {limit} lines" if lines <= limit else None

    # ---- scheduler --------------------------------------------------------------
    def schedule(self, features: list[dict]) -> None:
        workers = max(int(self.cfg.get("workers", 1)), 1)
        ports = [int(self.cfg.get("base_port", 8100)) + i for i in range(workers)]
        merged: set[str] = set()
        failed: set[str] = set()
        pending = list(features)
        running: dict = {}   # future -> (feature, port)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            while True:
                for feat in list(pending):
                    if self.stop or len(running) >= workers:
                        break
                    if failed & set(feat["depends_on"]):
                        pending.remove(feat)
                        failed.add(feat["id"])
                        with self.lock:
                            self.report["features"].append(
                                {"id": feat["id"], "passed": False, "skipped": "dependency failed"})
                        continue
                    if not set(feat["depends_on"]) <= merged:
                        continue
                    if any(overlaps(feat["touches"], f["touches"]) for f, _ in running.values()):
                        continue
                    pending.remove(feat)
                    port = ports.pop(0)
                    self.active += 1
                    running[pool.submit(self.run_feature, feat, port)] = (feat, port)
                if not running:
                    break
                done, _ = wait(running, return_when=FIRST_COMPLETED)
                for fut in done:
                    feat, port = running.pop(fut)
                    self.active -= 1
                    ports.append(port)
                    (merged if fut.result()["passed"] else failed).add(feat["id"])
        for feat in pending:   # never started (budget stop)
            self.report["features"].append({"id": feat["id"], "passed": False,
                                            "skipped": self.stop or "not scheduled"})

    # ---- run --------------------------------------------------------------------
    def run(self, spec_path: Path) -> int:
        if self.human_merge and not sys.stdin.isatty():
            raise SystemExit("require_human_merge is on but stdin is not a terminal; "
                             "run interactively or pass --yes")
        if self.wt_root.exists():   # leftovers from a crashed run
            shutil.rmtree(self.wt_root)
        failures = ""
        if self.base is not None:   # plan from what is actually broken, not from scratch
            acc0 = run_acceptance(spec_path.parent, self.base)
            if acc0.passed:
                log(f"{self.base.name} already passes the acceptance tests; nothing to build")
                return 0
            failures = summarize_failures(acc0.log)
            log(f"{self.base.name} fails acceptance: {len(failures.splitlines())} lines to planner")
        log(f"planning {spec_path.name} with {planner_model(spec_path, self.cfg)}")
        self.main, prun = plan(spec_path, self.cfg, self.remaining(), self.base, failures)
        self.account(prun)
        if prun.budget_hit:
            raise SystemExit(f"planner hit the token budget ({self.budget}); "
                             "raise max_tokens_per_run")
        self.main_branch = git(self.main, "symbolic-ref", "--short", "HEAD")
        self.main_sha = git(self.main, "rev-parse", "HEAD")
        features = validate_features(json.loads((self.main / "features.json").read_text()))
        self.report["plan"] = [{k: f[k] for k in ("id", "depends_on", "touches")}
                               for f in features]
        log(f"planned {len(features)} features (tokens {fmt_tokens(prun.tokens)}, "
            f"{self.status_line()})")
        units = batch_features(features, int(self.cfg.get("batch_max_features", 1)))
        self.report["batches"] = [u.get("members", [u["id"]]) for u in units]
        for u in units:
            log(f"  {u['id']} depends_on={u['depends_on']} touches={u['touches']}")

        self.schedule(units)

        passed = all(f.get("passed") for f in self.report["features"])
        status = self.stop or ("complete" if passed else "blocked")
        acc = run_acceptance(spec_path.parent, self.main)
        self.report.update(status=status, acceptance_passed=acc.passed,
                           acceptance_log=acc.log[-3000:],
                           seconds=round(time.time() - self.report["started"]),
                           commits=git(self.main, "rev-list", "--count", "HEAD"))
        runs = ROOT / "runs"
        runs.mkdir(exist_ok=True)
        out = runs / f"{spec_path.parent.name}-{time.strftime('%Y%m%d-%H%M%S')}.json"
        out.write_text(json.dumps(self.report, indent=2))
        append_usage(self.report, out)
        ws, we = self.report["weekly_util_start"], self.report["weekly_util_end"]
        used = ("n/a" if ws is None or we is None
                else f"+{(we - ws) * 100:.0f}% ({fmt_pct(ws)} -> {fmt_pct(we)})")
        log(f"status={status} acceptance={'PASS' if acc.passed else 'FAIL'} "
            f"time={self.report['seconds']}s report={out.relative_to(ROOT)}")
        log(f"total tokens {fmt_tokens(self.report['tokens'])}; weekly limit used {used}")
        return 0 if status == "complete" and acc.passed else 1


def main(spec: str, auto_merge: bool = False, base: str | None = None) -> int:
    spec_path = (ROOT / spec).resolve() if not Path(spec).is_absolute() else Path(spec)
    base_path = ROOT / "workspace" / base if base else None
    return Factory(load_config(), spec_path, auto_merge, base_path).run(spec_path)


def parse_args(argv: list[str]) -> tuple[str, bool, str | None]:
    """-> (spec, auto_merge, base). Raises SystemExit with usage on bad arguments."""
    auto, base, rest = False, None, []
    it = iter(argv)
    for a in it:
        if a == "--yes":
            auto = True
        elif a == "--from":
            base = next(it, None)
            if not base:
                sys.exit(__doc__)
        else:
            rest.append(a)
    if len(rest) != 1:
        sys.exit(__doc__)
    return rest[0], auto, base


if __name__ == "__main__":
    spec, auto, base = parse_args(sys.argv[1:])
    sys.exit(main(spec, auto_merge=auto, base=base))
