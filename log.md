# Factory Log

Version history of the software factory. Every eval change and every structural change to the factory gets an entry here, newest at the bottom.

Entry format: `## vX.Y — YYYY-MM-DD — <title>`, then **Type** (structure | eval | config), **Changes**, **Why**.

---

## How the factory is built

Spec in → working, tested software out, with agents doing the building and mechanical checks deciding what passes.

1. **Planner (initializer):** reads `spec.md` and writes `features.json`, `progress.md` and `init.sh`.
2. **Generator:** one agent session per feature. It reads `progress.md` and the git log, implements the feature, and commits.
3. **Gate:** lint + tests, no LLM. A feature can't pass without it.
4. **Evaluator:** an agent reviews the diff and the running app against a rubric; failures go back to the generator as feedback.
5. **Orchestrator:** runs the loop with retry limits, budget caps, parallel workers (later) and human approval before merging.

Guiding rules: `AGENTS.md` is a short map, not a manual. Acceptance tests in `evals/` are never edited by agents. Every failure becomes a rule, test or AGENTS.md line, not just a retry.

Based on Anthropic (long-running harnesses, planner/generator/evaluator) and OpenAI (harness engineering, Symphony). See `notes/concepts.md`.

---

## v0.1 — 2026-12-05 — Scaffold
**Type:** structure, eval, config
**Changes:**
- Repo initialised (`git init`, `.gitignore` ignoring `workspace/`, `runs/`, `.env`).
- `AGENTS.md`: repo map + 6 rules for coding agents.
- `factory/config.yaml`: generator `claude-sonnet-5-5`, planner `claude-opus-5-5`, 3 retries/feature, 40 turns/session, $5/run cap, 1 worker, human merge required, gate = ruff + pytest.
- Eval `evals/todo_cli`: spec for a stdlib todo CLI (add/list/done/rm, error on unknown id) + 2 acceptance tests; `conftest.py` loads the built app from `FACTORY_APP_DIR`.
**Why:** Step 1 of the plan: fixed target and rules before any agent code exists.
**Not yet working:** no planner/generator/gate/evaluator/orchestrator code. Agent SDK needs Python ≥3.10 (machine has 3.9.6).

## v0.2 — 2026-12-05 — Single-agent loop (planner → generator → gate)
**Type:** structure, config
**Changes:**
- Runtime: `.venv` on Python 3.12 (Homebrew) with `claude-agent-sdk` 0.2.190, pyyaml, pytest, ruff. Auth uses the logged-in Claude CLI.
- `factory/common.py`: config loader, shell/git helpers, `run_agent()` (the only place agents are launched). Agents get file tools plus an allowlist of shell commands (git, python, pytest, ruff, ls, cat, mkdir, chmod); `permission_mode="dontAsk"` denies everything else. Per-session turn and $ caps.
- `factory/planner.py`: creates `workspace/<eval>/` as its own git repo, copies the spec in as `SPEC.md`, and has the planner model write `features.json` (3–8 features), `progress.md` and `init.sh`. Output is validated, then committed.
- `factory/generator.py`: one session per feature. Reads SPEC/progress/git log, implements, writes tests, commits. On retry it gets the last gate log as feedback.
- `factory/gate.py`: `run_gate()` runs lint + project tests (no LLM). `run_acceptance()` runs the eval's acceptance tests against the built app once all features are done.
- `factory/orchestrator.py`: plan → per feature (generate → gate, up to 3 attempts) → mark done in `features.json`/`progress.md` → acceptance → JSON report in `runs/`. Stops on a blocked feature (writes the blocker to `progress.md`) or when the budget runs out.
- `config.yaml`: gate commands now use `{python}` (the factory venv interpreter).
**Why:** Step 2 of the plan: the smallest loop that can take a spec to tested code.
**Not yet:** evaluator agent, parallel workers/worktrees, human merge gate (`require_human_merge` is read but not enforced yet).

### v0.2 first run — todo_cli
**Result:** complete, acceptance PASS, 5 features, 6 generator sessions, **$1.75**, **183 s**. F1 needed 2 attempts; F2–F5 passed first time. Report: `runs/todo_cli-20261205-132818.json`.
**Problems found:**
1. F1's first gate failure can't be diagnosed: gate logs weren't kept for failed attempts.
2. The F3 generator never committed, so its code landed in the orchestrator's `chore(F3)` commit.
3. `__pycache__/*.pyc` files were committed (the workspace had no `.gitignore`).

## v0.2.1 — 2026-12-05 — Fixes from first run
**Type:** structure
**Changes:**
- `planner.py`: writes `.gitignore` (`__pycache__/`, `*.pyc`, `.pytest_cache/`, `.ruff_cache/`) into the workspace before the first commit. (fixes 3)
- `orchestrator.py`: each attempt now records the tail of its gate log (`gate_logs`) and whether the generator made its own `feat(<id>)` commit (`agent_committed`) in the run report, and warns when it didn't. (fixes 1, detects 2)
**Why:** Every failure becomes a rule. **Verified:** lint + import only; not re-run yet.

## v0.3 — 2026-12-05 — Token & weekly-limit reporting
**Type:** structure
**Changes:**
- `common.py`: `run_agent()` now captures token usage from each `ResultMessage` (input, output, cache read, cache write) and the weekly (`seven_day`) utilization from the CLI's `RateLimitEvent` (`raw.unifiedWindows.seven_day.utilization`). Added `fmt_tokens()` / `fmt_pct()`.
- `orchestrator.py`: console lines show tokens (`in / out / cached`) and the current weekly %, not $. The final line shows total tokens and weekly limit used by the run (`+N% (start -> end)`). The JSON report stores `tokens` (total and per attempt) plus `weekly_util_start` / `weekly_util_end`.
- `$` is still tracked in the JSON report and still enforces `max_budget_usd_per_run`; it just isn't printed.
**Why:** On a subscription plan, tokens and weekly-limit % matter more than API-equivalent dollars.
**Limits:** the CLI reports utilization in whole percents, so small runs may show +0%. The value arrives at the start of each session, so the "end" reading misses the last session's own usage.
**Verified:** lint, import, formatter check. A probe call confirmed that the event and fields exist (weekly was at 5%). No full factory run yet.

## v0.4 — 2026-12-05 — Token budget replaces $ cap
**Type:** config, structure
**Decision:** cap each run at **50,000 tokens (input + output, cache excluded)**. A 0.5%-of-weekly-limit cap was rejected for these reasons:
- The CLI reports weekly utilization in whole percents (e.g. `0.05`), so 0.5% can't be measured.
- The weekly figure covers all account usage (other chats too), so it can't be attributed to a run.
- It only updates at the start of each session, so it can't stop a session that's running.
- Tokens are exact, per run, and checkable after every reply.
Cache tokens are excluded because every session writes ~34k tokens of cached system prompt before doing any work; counting them would use up most of the cap immediately. They're still reported.
**Changes:**
- `config.yaml`: `max_budget_usd_per_run: 5.00` → `max_tokens_per_run: 50000`.
- `common.py`: `run_agent()` now uses `ClaudeSDKClient`. During a session it tracks fresh tokens per reply and calls `client.interrupt()` when the budget is exceeded. Streamed usage reports a placeholder output count (e.g. 4 vs. an actual 229), so output is estimated from content length (~4 chars/token) while running; the final `ResultMessage` supplies exact totals. Added `fresh_tokens()`, `AgentRun.budget_hit`. `max_budget_usd` removed.
- `planner.py` / `generator.py`: take `token_budget` (remaining run budget) instead of `budget_usd`.
- `orchestrator.py`: remaining budget = cap − fresh tokens used. A session that hits the cap ends the run as `budget_exhausted`; a planner that hits it aborts. Console lines show `budget left N`.
**Verified:** a 50-token budget stopped the session cleanly (2 in / 234 out exact); a normal session completed (2 in / 55 out). No full factory run yet.
**Watch:** the reply that crosses the cap is still allowed to finish, so a run can overshoot by up to one reply. Whether 50k is enough for todo_cli (6–7 sessions) is untested; fresh input is tiny, so this is effectively an output-token budget.

## v0.5 — 2026-12-05 — Evaluator agent + feedback loop (plan step 3)
**Type:** structure, config
**Changes:**
- `factory/evaluator.py` (new): after the gate passes, an evaluator agent reviews the feature's whole diff (from the commit before its first attempt), runs the app, and checks that the tests really cover the acceptance criteria. It returns structured JSON (`passed`, `score` 1–5, `issues`) via the SDK's `output_format`. It is restricted to read and run tools. It fails closed: no verdict means a fail.
- `orchestrator.py`: per attempt the flow is generate → gate → commit rule → evaluate. Evaluator issues go back to the generator as feedback for the next attempt. After evaluation the orchestrator discards any files the evaluator left (`sh_clean`: git checkout + git clean). The report stores every evaluation (passed/score/issues/tokens).
- **New rule (from the v0.2 run):** the generator must make its own `feat(<id>)` commit, otherwise the gate fails with that message.
- `common.py`: `run_agent()` takes `tools` and `output_schema`, and returns `structured`.
- `config.yaml`: `evaluator_model: claude-sonnet-5-5`, `evaluator_min_score: 4`.

### v0.5 first run — todo_cli: BLOCKED on F1
**Result:** blocked, acceptance FAIL, 119 s, 15.4k output tokens, weekly 6% → 6%.
- F1 attempts 1–2: the gate failed because the generator never committed. Attempt 1 also hit ruff `PLW1510`, a rule outside the factory's intent.
- F1 attempt 3: the gate passed, but the evaluator failed it (score 4, `passed=false`): "Bash was denied (don't-ask mode)". It couldn't run anything, and no retries were left.
**Root cause:** factory agents loaded the **user's own Claude Code settings, hooks and plugins** (the SDK's default `setting_sources=None` loads everything). A personal PreToolUse hook blocked their first Bash call and `git commit`. The user-level ruff config added extra lint rules. A probe confirmed the denial; with isolation, `python`, `git add && git commit` and `pytest` all ran with zero denials.

## v0.5.1 — 2026-12-05 — Isolate agents from the host machine
**Type:** structure
**Changes:**
- `common.py`: `setting_sources=[]`, so agents never load user, project or local settings, hooks or plugins.
- `planner.py`: writes `ruff.toml` (`select = ["E", "F"]`) into the workspace, so lint results are the same on every machine.
- `evaluator.py`: the evaluator may run `pytest`.
**Why:** a factory must be reproducible. The agents' environment has to be defined by the factory, not by whoever runs it.

### v0.5.1 run — todo_cli: BLOCKED on F2
**Result:** blocked, acceptance FAIL, 91 s, 11.2k output tokens, weekly 6% → 7%. F1 passed gate + eval (score 4) on the first try.
- F2 eval FAIL (score 3): "Bash was denied after the first diff command". The evaluator tried to run the app in a temp dir (`mktemp`/`cd`/compound commands), which the narrow allowlist didn't cover. Its static review said the code looked correct.
- F2 attempts 2–3: the gate failed on the commit rule. The code was already committed, so the generator had nothing new to commit, but the rule demanded a new commit every attempt.

## v0.6 — 2026-12-05 — OS sandbox instead of command allowlist
**Type:** structure
**Changes:**
- `common.py`: agents get `Read, Write, Edit, Glob, Grep, Bash`, with Bash in the SDK's OS sandbox (`enabled`, `autoAllowBashIfSandboxed`, `allowUnsandboxedCommands: false`). A probe confirmed that a git commit in the workspace works while `touch ~/Desktop/...` is blocked ("Operation not permitted"). The sandbox also blocks the system temp dir, so `TMPDIR` = `<workspace>/.tmp` (gitignored).
- `evaluator.py`: tools are `Read, Glob, Grep, Bash` (no Write/Edit). It's told to run the app in `mktemp -d` and not to commit.
- `orchestrator.py`: the commit rule now checks for a `feat(<id>)` commit anywhere since the feature started, not per attempt. After evaluation the orchestrator does a hard reset to the pre-evaluation HEAD, then cleans the working tree, so the evaluator can't change history.
- `planner.py`: `.gitignore` includes `.tmp/`.
**Why:** allowlists break whenever an agent writes a normal compound shell command. A sandbox bounds what a command can *affect*, which is what actually matters (Anthropic *Managed Agents* / OpenAI *Inside the Codex sandbox*).

### v0.6 run — todo_cli: COMPLETE ✅
**Result:** complete, acceptance PASS, **103 s**, 5/5 features passed gate + evaluator (score 5) on the **first attempt**. Tokens: 76 in / **10.9k out** / 742.8k cached (39k of 50k budget left). Weekly 7% → 7%. Every feature has its own `feat()` commit; the workspace is clean afterwards.
**Gap found:** the evaluator reported no issues, and nothing in the report proves it actually executed the app.

## v0.6.1 — 2026-12-05 — Agent observability
**Type:** structure
**Changes:**
- `common.py`: `AgentRun` records `bash_calls` (each command, truncated to 120 chars) and `denials` (permission-refused tool calls, from `ResultMessage.permission_denials`).
- `orchestrator.py`: the report stores the evaluator's `bash_calls`/`denials` and each generator attempt's `generator_denials`. The console eval line shows `ran=N denied=M`.
**Why:** an evaluator that reviews code without running it looks the same as one that ran it unless the factory records its actions. Denials were the root cause of both blocked v0.5 runs and are now visible immediately.
**Verified:** probe with evaluator tools ran `python -c "print(7)"` → `bash_calls` captured, `denials=0`. No full factory run yet.
