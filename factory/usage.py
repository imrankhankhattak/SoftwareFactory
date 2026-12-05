"""TokenUsage.md: one row per factory run, so runs can be compared over the project's life.

The orchestrator appends a row at the end of every run. Backfill old reports with:
    python -m factory.usage runs/<report>.json [version] [note]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from .common import ROOT, fmt_pct

USAGE = ROOT / "TokenUsage.md"
HEADER = """# Token usage per factory run

One row per run, appended automatically by the orchestrator (`factory/usage.py`).
**Fresh** = input + output tokens: what `max_tokens_per_run` caps. Cache tokens are listed
separately. **Weekly** = account-wide 7-day utilization at the start → end of the run (whole
percents, includes other usage on the account).

| Run | Version | Spec | Status | Accept | Workers | Features | Time (s) | In | Out | Cache read | Cache write | Fresh | Weekly | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
"""


def factory_version() -> str:
    """Latest `## vX.Y` heading in log.md."""
    found = re.findall(r"^## (v[\d.]+)", (ROOT / "log.md").read_text(), flags=re.MULTILINE)
    return found[-1] if found else "?"


def append_usage(report: dict, report_path: Path, version: str | None = None,
                 note: str = "") -> None:
    t = report.get("tokens") or {}
    tin, tout = t.get("input_tokens", 0), t.get("output_tokens", 0)
    feats = [f for f in report.get("features", []) if "skipped" not in f]
    total = len(report.get("plan") or report.get("features", []))
    passed = sum(len(f.get("members") or [f["id"]]) for f in feats if f.get("passed"))
    ws, we = report.get("weekly_util_start"), report.get("weekly_util_end")
    weekly = "n/a" if ws is None or we is None else f"{fmt_pct(ws)} → {fmt_pct(we)}"
    tokens = ([f"{tin:,}", f"{tout:,}", f"{t.get('cache_read_input_tokens', 0):,}",
               f"{t.get('cache_creation_input_tokens', 0):,}", f"{tin + tout:,}"]
              if t else ["n/a"] * 5)
    row = [report_path.stem, version or report.get("factory_version", "?"),
           Path(report.get("spec", "?")).parent.name, report.get("status", "?"),
           "PASS" if report.get("acceptance_passed") else "FAIL",
           str(report.get("workers", 1)), f"{passed}/{total}", str(report.get("seconds", "?")),
           *tokens, weekly, note.replace("|", "/")]
    if not USAGE.exists():
        USAGE.write_text(HEADER)
    with USAGE.open("a") as fh:
        fh.write("| " + " | ".join(row) + " |\n")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    path = Path(sys.argv[1])
    append_usage(json.loads(path.read_text()), path,
                 sys.argv[2] if len(sys.argv) > 2 else None,
                 sys.argv[3] if len(sys.argv) > 3 else "")
