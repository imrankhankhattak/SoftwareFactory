"""Shared helpers: config, shell, git, and the one place agents are launched."""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    RateLimitEvent,
    ResultMessage,
)

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable
VENV_BIN = str(Path(PYTHON).parent)

# Agents get file tools and Bash. Bash runs inside the OS sandbox (macOS Seatbelt / Linux
# bubblewrap): writes are confined to the workspace, and unsandboxed escapes are disabled.
ALLOWED_TOOLS = ["Read", "Write", "Edit", "Glob", "Grep", "Bash"]
# allowLocalBinding: tests start local HTTP servers; without it every such test fails with EPERM.
SANDBOX = {"enabled": True, "autoAllowBashIfSandboxed": True, "allowUnsandboxedCommands": False,
           "network": {"allowLocalBinding": True}}


def load_config() -> dict:
    return yaml.safe_load((ROOT / "factory" / "config.yaml").read_text())


def sh(cmd: str, cwd: Path, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, check=False,
                          env={**os.environ, **(env or {})})


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


TOKEN_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens",
              "cache_creation_input_tokens")


@dataclass
class AgentRun:
    ok: bool
    cost_usd: float
    turns: int
    result: str
    tokens: dict = field(default_factory=dict)
    weekly_util: float | None = None   # seven_day utilization 0..1, last seen in session
    budget_hit: bool = False           # session stopped early: token budget reached
    structured: Any = None             # parsed output when output_schema is given
    bash_calls: list[str] = field(default_factory=list)   # commands the agent ran (truncated)
    denials: int = 0                   # tool calls refused by permissions


def fresh_tokens(t: dict) -> int:
    """Tokens that count against the budget: input + output, cache excluded."""
    return t.get("input_tokens", 0) + t.get("output_tokens", 0)


def fmt_tokens(t: dict) -> str:
    def k(n: int) -> str:
        return f"{n / 1000:.1f}k" if n >= 1000 else str(n)
    cached = t.get("cache_read_input_tokens", 0) + t.get("cache_creation_input_tokens", 0)
    return (f"{k(t.get('input_tokens', 0))} in / {k(t.get('output_tokens', 0))} out"
            f" / {k(cached)} cached")


def fmt_pct(u: float | None) -> str:
    return "n/a" if u is None else f"{u * 100:.0f}%"


def _est_out_tokens(msg: AssistantMessage) -> int:
    """Streamed usage reports a placeholder output count, so estimate (~4 chars/token)."""
    chars = 0
    for b in msg.content:
        chars += len(getattr(b, "text", "") or "") + len(getattr(b, "thinking", "") or "")
        if getattr(b, "input", None) is not None:
            chars += len(json.dumps(b.input))
    return chars // 4


def run_agent(prompt: str, cwd: Path, model: str, max_turns: int,
              token_budget: int, system_prompt: str,
              tools: list[str] | None = None, output_schema: dict | None = None,
              env: dict | None = None) -> AgentRun:
    """Run one agent session; stop it early once fresh tokens exceed token_budget."""
    tmp = Path(cwd) / ".tmp"
    tmp.mkdir(exist_ok=True)
    options = ClaudeAgentOptions(
        cwd=str(cwd),
        model=model,
        max_turns=max_turns,
        system_prompt=system_prompt,
        allowed_tools=tools if tools is not None else ALLOWED_TOOLS,
        permission_mode="dontAsk",
        setting_sources=[],   # isolation: never load the user's settings, hooks or plugins
        sandbox=SANDBOX,      # Bash writes confined to cwd (v0.6 intent; wired in v0.7)
        output_format={"type": "json_schema", "schema": output_schema} if output_schema else None,
        env={"PATH": f"{VENV_BIN}:{os.environ.get('PATH', '')}", "TMPDIR": str(tmp),
             **(env or {})},
    )

    async def _go() -> AgentRun:
        last = AgentRun(False, 0.0, 0, "no result")
        weekly = None
        # Live estimate. One reply streams as several messages sharing a message_id.
        seen: dict[str, dict] = {}      # message_id -> usage (input side is accurate)
        est_out: dict[str, int] = {}    # message_id -> estimated output tokens
        hit = False
        bash: list[str] = []
        async with ClaudeSDKClient(options=options) as client:
            await client.query(prompt)
            async for msg in client.receive_response():
                if isinstance(msg, AssistantMessage):
                    bash.extend(str(b.input.get("command", ""))[:120] for b in msg.content
                                if getattr(b, "name", None) == "Bash"
                                and isinstance(getattr(b, "input", None), dict))
                if isinstance(msg, AssistantMessage) and msg.usage and not hit:
                    mid = msg.message_id or str(len(seen))
                    seen[mid] = msg.usage
                    est_out[mid] = est_out.get(mid, 0) + _est_out_tokens(msg)
                    streamed = {key: sum(int(u.get(key) or 0) for u in seen.values())
                                for key in TOKEN_KEYS}
                    streamed["output_tokens"] = max(streamed["output_tokens"],
                                                    sum(est_out.values()))
                    if fresh_tokens(streamed) > token_budget:
                        hit = True
                        await client.interrupt()   # stop cleanly; ResultMessage still follows
                elif isinstance(msg, RateLimitEvent):
                    win = msg.rate_limit_info.raw.get("unifiedWindows", {}).get("seven_day", {})
                    if win.get("utilization") is not None:
                        weekly = float(win["utilization"])
                elif isinstance(msg, ResultMessage):   # exact totals
                    usage = msg.usage or {}
                    last = AgentRun(not msg.is_error and not hit, msg.total_cost_usd or 0.0,
                                    msg.num_turns,
                                    "stopped: token budget reached" if hit
                                    else (msg.result or msg.subtype),
                                    tokens={key: int(usage.get(key) or 0) for key in TOKEN_KEYS},
                                    budget_hit=hit, structured=msg.structured_output,
                                    denials=len(msg.permission_denials or []))
        last.weekly_util = weekly
        last.bash_calls = bash
        return last

    return asyncio.run(_go())
