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

## v0.7 — 2026-12-05 — Parallel workers in git worktrees + serial merge queue (plan step 4)
**Type:** structure, eval, config
**Changes:**
- `planner.py`: features get `depends_on` (ids) and `touches` (paths). `validate_features()` checks unique ids, known deps and no cycles. Old plans without these fields fall back to sequential (`depends_on` = previous feature, `touches` = `["*"]`). New rule: parallelism must never change the deliverable that SPEC.md describes.
- `orchestrator.py` rewritten around a `Factory` class:
  - **Scheduler:** a thread pool of `workers`. A feature starts when all its deps are merged and its `touches` don't overlap those of any running feature. Features whose deps fail are skipped.
  - **Worktree per feature:** `workspace/<eval>.worktrees/<id>` on branch `feat/<id>`, with `FACTORY_PORT` = `base_port` + slot. Worktrees are removed afterwards; unmerged branches are kept for inspection. Leftover worktrees from a crashed run are deleted at start.
  - **Orchestrator-owned commits (option A):** agents never commit. After the gate passes the orchestrator commits `feat(<id>): <title>`, first restoring `features.json`/`progress.md` to the base version. The v0.5 "generator must commit" rule is replaced by "no code changed → fail".
  - **Merge queue (serial, `merge_lock`):** rebase onto main → re-run the gate → `merge --ff-only` → `chore(<id>): merged`. A rebase conflict resets the branch to main and the generator gets its previous diff as feedback. A gate failure after rebase becomes feedback too.
  - **Ref guard:** the sandbox lets an agent in a worktree write the shared `.git`. A probe confirmed an agent could `git update-ref refs/heads/main`. After every agent session the orchestrator checks that main equals its own record (`main_sha`, updated only by orchestrator writes) and that the worktree is still on its branch. It restores and fails the attempt otherwise.
  - **Budget:** shared counters behind a lock. Each session's cap is remaining ÷ running workers.
  - One crashing feature is recorded as an error and doesn't take down the other workers.
- `generator.py`: told not to commit or run git commands that write, not to edit `progress.md`, to run `init.sh` if present, and to use `$FACTORY_PORT`.
- `common.py`: **fix: `sandbox=SANDBOX` was never passed to the agents, so v0.6–v0.6.1 runs were NOT sandboxed** despite the v0.6 entry. Now wired. The probe showed `touch ../outside.txt` → "Operation not permitted". `TMPDIR` is set (the CLI overrides it inside the sandbox with its own temp dir). `run_agent(env=…)` was added.
- `planner.py`: workspace `.gitignore` now really includes `.tmp/` (the v0.6 entry claimed it did).
- `factory/usage.py` + `TokenUsage.md`: each run appends one row (version, status, acceptance, workers, features, time, in/out/cache tokens, fresh total, weekly %). Earlier runs were backfilled from `runs/*.json`.
- `config.yaml`: `workers: 2`, `base_port: 8100`.
- `evals/todo_cli/spec.md`: now says "single file `todo.py` (no other modules)". The acceptance tests already assumed this (they copy only `todo.py`). Tests unchanged.
**Why:** step 4 of the plan. Independent features run concurrently and main only ever moves through one gated queue.

### v0.7 dev runs (todo_cli, 2 workers)
1. **Blocked.** F2+F3 ran in parallel and merged, but F4/F5 failed 3× on "main was moved". The guard compared main with a pre-session snapshot, so another worker's legitimate merge looked like a violation, and the guard **rolled main back**, undoing real merges. Fixed: the guard compares against the orchestrator's `main_sha`, and the main working tree is reset after a restore.
2. **Complete, acceptance FAIL.** All 6 features were merged (F2‖F3, F4‖F5). The planner had split the app into `store.py`/`cmd_*.py` so features could run in parallel, but the acceptance fixture copies only `todo.py`. Fixed with the spec clarification and the planner rule above.
3. **Complete, acceptance PASS** (`runs/todo_cli-20261205-143730.json`): 4 features, all first-attempt, 104 s, 64 in / 11.1k out fresh tokens (39k of 50k left). Every feature touches `todo.py`, so the scheduler ran them **sequentially**, the correct fallback for a single-file spec. Parallel speed-up was shown in dev run 2 (F2‖F3, F4‖F5) and needs a multi-file eval to measure properly.
**Not yet:** a multi-file eval to measure parallel speed-up; human approval before merge (`require_human_merge` still not enforced, plan step 5).

## v0.8 — 2026-12-05 — Human approval before merge (plan step 5)
**Type:** structure, config
**Changes:**
- `orchestrator.py`: `require_human_merge` is now enforced. In the merge queue, after the rebase and the gate re-run and just before the fast-forward, `Factory.approve()` shows the feature, the evaluator score and issues, and the diffstat. The prompt runs inside `merge_lock`, so you get one at a time while the other workers keep going.
  - `y`: merge. `n <comment>`: reject; the comment goes to the generator as feedback and uses up one retry. `d`: show the full diff. `q`: stop the run; the branch is kept and queued merges are refused.
  - EOF at the prompt counts as `q`. If stdin is not a terminal, the run stops at startup unless `--yes` is passed. `--yes` merges automatically.
  - Report: each merged feature has `approved_by: human|auto`, and the run has a `human_wait_seconds` total. A human stop gives `status=human_stopped`.
**Why:** step 5 of the plan. A human decides what lands on main, not only the gate and evaluator.
**Verified:** a scripted check on a temp repo, with the gate stubbed: y, n+comment, d→y, q, EOF, a queued merge after q, the non-terminal guard and `--yes` all behave as described. No full factory run yet.

### v0.8 run (todo_cli, 2 workers, interactive)
**Complete, acceptance PASS** (`runs/todo_cli-20261205-145040.json`): 5 features, all first attempt, evaluator 5/5 on each. Every merge had `approved_by: human` (d→y each time). 209 s total, 89 s of it waiting at prompts. 80 in / 12.2k out fresh tokens.
- Fix: `human_wait_seconds` is rounded after each addition (the float sum showed `89.09999…`).
**Not yet exercised in a real run:** `n <comment>` → generator retry, and `q`. Both are covered only by the scripted check.

## v0.8.1 — 2026-12-05 — Single-agent baseline (plan step 6a)
**Type:** structure, eval
**Changes:**
- `factory/baseline.py`: one plain agent (`model` from config) builds the whole spec in one session in `workspace/<eval>.baseline/`. Same workspace setup, gate and hidden acceptance tests as the factory. Report in `runs/<eval>-baseline-*.json` plus a `baseline` row in `TokenUsage.md`.
- `notes/postmortem-token-cost.md`: why the factory used more tokens, kept as input for a later postmortem.
**Why:** the factory's token cost had to be compared with a plain coding agent on measured numbers, not an estimate.
**Result (todo_cli):** baseline PASS in 18 s, 7 turns, 2.5k out, 89k cached, $0.09. Factory v0.8: 12.2k out, 940k cached, $0.94, ~120 s machine time. That's about 10× the cost for the same acceptance result. Rule: a spec this small doesn't justify the factory; 6b (evaluator `auto`, batching features that touch the same files) and 6c (a multi-file eval) must show where the factory earns its overhead.

## v0.9 — 2026-12-05 — Cost cuts: evaluator auto mode, feature batching, small-spec planner (plan step 6b)
**Type:** structure, config
**Changes:**
- `orchestrator.py`: `evaluator_mode` = `always` | `auto` | `off`. In `auto` the evaluator is skipped when the gate passed and the diff is ≤ `evaluator_max_diff_lines` changed lines. The skip is recorded as `evaluations: [{"skipped": reason}]`, and the approval prompt says "evaluator skipped". The hidden acceptance tests still run at the end.
- `planner.py`: `batch_features()` merges features whose `touches` overlap into one work unit (`id` = `F1+F2+…`, with `members`), up to `batch_max_features`. Overlapping features could never run in parallel, so this only removes per-session overhead. A merge that would create a dependency cycle is skipped. `features.json` is unchanged; `mark_done` marks every member, and `TokenUsage.md` counts members. `overlaps()` moved here from `orchestrator.py`.
- `planner.py`: specs shorter than `small_spec_chars` are planned with `model` (Sonnet) instead of `planner_model` (Opus).
- `generator.py`: the prompt accepts a batch ("this feature (or batch of features)").
- `config.yaml`: `evaluator_mode: auto`, `evaluator_max_diff_lines: 150`, `batch_max_features: 4`, `small_spec_chars: 3000`.
**Why:** the 6a baseline showed the factory cost ~10× a single agent on todo_cli (`notes/postmortem-token-cost.md`). Per-session overhead (11 sessions × ~14.5k) and evaluators that found nothing were most of it.

### v0.9 run (todo_cli, 2 workers, `--yes`)
**Complete, acceptance PASS** (`runs/todo_cli-20261205-151139.json`): 5 features in 2 batches (F1+F2+F3+F4, F5), both first attempt, evaluator skipped on both (diffs of 116 and 31 lines). 3 sessions, 36 s, 4.6k out, 204k cached, $0.23.
- Compared with v0.8: 12.2k → 4.6k output (−62%), 940k → 204k cached (−78%), $0.94 → $0.23, ~120 s → 36 s of machine time.
- Compared with the baseline: still ~2.5× its cost ($0.09). That is the planner session plus one extra generator session.
- Trade-off: on small diffs nothing independent checks the work before merge except the gate and, if enabled, the human. Use `evaluator_mode: always` when the generator's own tests are not trusted.
**Not yet:** 6c, a multi-file eval where batching keeps the parallel units separate and the evaluator's value can be measured.

## v0.10 — 2026-12-11 — Continue from a workspace (`--from`), workflow_core_a eval
**Type:** structure, eval, config
**Changes:**
- `planner.py`: `plan(..., base=None)`. With a base workspace, the new workspace starts as a clone of it (history kept, `origin` removed, old `features.json`/`progress.md` deleted) instead of an empty repo, and the planner prompt adds `CONTINUE` ("extend, never rewrite"). Using its own workspace as the base is rejected.
- `orchestrator.py`: `--from <workspace_name>` flag (`parse_args`), recorded as `"from"` in the run report.
- `tests/test_planner_from.py`: the first factory unit tests (agent faked).
- `evals/workflow_core_a/`: part A of the SoftwareToMake.md core loop (schema, store, Playwright recorder, observation, deterministic compiler). It has pinned interfaces, a test-owned fixture invoice app, acceptance tests mapped to AC-01…07/13/14, and `DEVIATIONS.md` (the §22 sign-off).
- `config.yaml`: `max_turns_per_session` 40 → 60, `max_tokens_per_run` → 150000.
- `requirements.txt`: eval dependencies (jsonschema, playwright, pytest-timeout, fastapi, httpx, uvicorn). The gate and acceptance tests run with the factory venv, so they are installed there.
**Why:** SoftwareToMake.md is far bigger than one run. It is split into runs that build on each other, and `planner.plan` used to `rmtree` the workspace, so a later run could not extend an earlier one.

## v0.11 — 2026-12-11 — workflow_core_b eval (review, executor, API)
**Type:** eval, config
**Changes:**
- `evals/workflow_core_b/`: part B of the core loop, run with `--from workflow_core_a`. It pins `WorkflowRepo` (versions, approve with a sha256 checksum, publish/archive, history, executions), the executor (`resolve()` with the §9.5 order, visible-only matching, `AmbiguousTargetError` never clicks, `requires_human_intervention`, cancel, redaction of sensitive inputs) and a FastAPI `create_app(db_path)`. It has 54 acceptance tests, including `test_e2e.py`: record → compile → fix target → approve → publish → 20 parametrised API executions checked through the fixture server's request log.
- The fixture app is copied from part A. `new.html` now saves supplier, amount and pin length in the URL, and `exec.html` covers ambiguous, hidden, delayed and test-id targets.
- Checked with a throwaway reference implementation: 5 out of 5 runs pass 54/54. An empty app dir gives 9 failed and 45 errors.
- `workflow_core_a/DEVIATIONS.md` signed. `config.yaml`: `workers` 5 → 2.
**Why:** Run A passed (7/7, 54.6k fresh tokens, $2.36). Part B completes the record → execute loop. The 150k budget stays.

### v0.11 run (workflow_core_b, `--from workflow_core_a`, 2 workers)
**Complete, acceptance PASS** (`workflow_core_b-20261211-013053`): 6/6 features, 736 s, 40.5k fresh tokens (weekly 39% → 40%).
**Manual test** (a human recorded a session in headed Chromium on the fixture app, then the workflow was approved, published and executed through the API):
- Works: compile (9 steps, 4 inputs, PIN marked sensitive), approve → publish → history, executions with 3 different suppliers saved the right invoice, a missing input → 422, the PIN is never in the db.
- Gap 1: **no user entry point for recording.** Recording needs Python (`record(page, ...)`). The API only accepts events posted to it, so a manual test needed a helper script. → The next slice must add a way to start and stop a recording without code.
- Gap 2: a supplier that isn't in the list fails with `TargetNotFoundError: no visible element matched the target`, with no step name, option or `{{variable}}`. → Error messages must say what was being looked for (by variable name, never by value).
- Gap 3: a click that navigates also recorded a separate `navigate` step, and all later events got nearly the same timestamp. **Cause:** the helper script blocked in `input()` while the user clicked. The Playwright sync API delivers binding and `framenavigated` callbacks only while its thread is inside a Playwright call, so every event was held back until stop. This was reproduced headless, with a 2.5 s pause between clicks. → Any recorder that waits for a human must keep pumping events (`page.wait_for_timeout` in a loop). This is now an acceptance test in `studio_a`.
**Rule:** acceptance tests prove the pinned interfaces. They do not prove the product can be used. Every slice now ends with a manual run through the user's entry point before the next slice is planned.

## v0.12 — 2026-12-11 — studio_a eval (record from the API, web studio, `serve`)
**Type:** eval
**Changes:**
- `evals/studio_a/`: the first slice a person can use without code. Recording runs through the API (`POST /recordings` launches a visible Chromium on its own thread, which pumps events; tests drive it over CDP with `connect_over_cdp`). It also adds a single-page studio at `GET /` (record, review/edit/delete steps, approve, publish, run with an inputs form, history, executions), `GET /workflows`, run errors that name the step, the target and the `{{variable}}`, and `python -m wfcore serve`.
- Fixture invoice app: the supplier is a free-text field (any name, no suggestion list), and a small server (`fixtures/invoice_server.py`) stores invoices under `POST/GET /api/invoices`, so a run can be checked on the Invoices page.
- Compiler fixes from a second manual test (studio): (1) clicks on page or form backgrounds (no role, container tag or text over 80 characters) are dropped, because they became steps that targeted the whole page's text; (2) a `search_select` option is always `{{name}}`, overriding part A's equal-text rule. Typing "Cob" and picking "Cobalt IT Services" used to fix the workflow to that one supplier.
- 23 acceptance tests. `test_regression.py` runs the `workflow_core_a` and `workflow_core_b` acceptance tests again against the new build, because `run_acceptance` only runs the current eval's tests and this slice changes the executor.
- Checked with a throwaway reference implementation: 5 out of 5 runs pass 23/23. The part-B build fails the new tests, and the 2 regression tests pass.
- `DEVIATIONS.md` for this slice (signed).
- `config.yaml`: `max_tokens_per_run` 150000 → 250000, for the larger studio slice (UI, recording thread, 23 acceptance tests).
**Why:** the manual test of v0.11 (gaps 1 to 3 above). Working software comes first: a person must be able to record, review, approve and run without writing code.

### v0.12 run 2 (studio_a, `--from studio_a_base`, 2 workers)
**Blocked, acceptance FAIL** (`studio_a-20261211-033941`): 1/5 features, 465 s, 10k fresh tokens. The base already built the whole spec, so the planner invented 5 test-only "conformance" features. Three of them failed the gate with "No code was changed". F4 failed on `Address already in use`, because several test modules bound the same `$FACTORY_PORT` in one pytest session. F2's retries 2 and 3 ran agent sessions that produced 0 tokens, with no record of why. The real acceptance bug was not planned. **Cause:** a second Run left the old "completed" status on screen until the new run returned, so the test read the invoice too early. It was fixed by hand in the workspace (the run status shows "running" straight away, and the previous run is restored when a run is rejected).

## v0.13 — 2026-12-11 — plan `--from` runs from failures; test ports; empty sessions
**Type:** factory
**Changes:**
- `orchestrator.run`: with `--from`, the base workspace's acceptance tests run first. If they pass, there is nothing to build and the run exits 0. Otherwise `planner.summarize_failures` (only the `FAILED`/`ERROR`/`E` lines, never the test source) goes to the planner as a QA report.
- `planner.CONTINUE`: every feature must change application code; never plan test-only features; check the code against SPEC.md first.
- `generator.PROMPT` and AGENTS.md rule 6: servers started by tests bind port 0, never `$FACTORY_PORT` or a fixed port.
- `orchestrator.run_feature`: a generator session's error result is recorded in `generator_errors`. A session with 0 fresh tokens stops the feature with `error` instead of using up retries without a trace.
- `tests/test_planner_from.py`: `summarize_failures` keeps only test ids and assertion messages.
**Why:** v0.12 run 2 (above).

### v0.13 run (studio_a, `--from studio_a_base`, 2 workers)
**Blocked, acceptance FAIL** (`studio_a-20261211-103811`): 1/2 features, 560 s, 36.8k fresh tokens. The 5-line QA report (`'Zephyr Brand-New Co' == 'a'`) led the planner to a wrong cause, so it planned search_select typing and combobox grouping instead of the stale run status. F1 merged and broke the `workflow_core_a` regression test. F2 followed the new port-0 rule, the evaluator rejected that as outside `touches`, and the reverted ports collided again. The evaluator could not run any test that binds a port (sandbox `EPERM`), so it judged from the code alone.

## v0.14 — 2026-12-11 — evaluator can bind ports; QA report shows steps; port rule in evaluator
**Type:** factory
**Changes:**
- `common.SANDBOX`: `network.allowLocalBinding: true`. Agents' Bash (evaluator included) can now start local test servers.
- `evaluator.PROMPT`: switching test servers to port 0 is always allowed, even outside `touches`.
- `planner.summarize_failures`: for each failing line (`>`), it keeps up to 8 test steps before it, plus the `E`/`FAILED`/`ERROR` lines (at most 80 lines). The QA report says the assertion is a symptom and the planner should read the steps to find the cause.
- `workspace/studio_a_base` (not tracked here): test servers in `test_execute.py`, `test_api.py` and `test_resolve.py` bind port 0 (commit `b1eed6b` in that repo).
**Why:** v0.13 run (above).

### v0.14 runs (studio_a)
1. `--from studio_a_base` (`studio_a-20261211-104830`): **complete, acceptance FAIL**. 1/1 features, 314 s, 6.8k fresh tokens. The QA report with test steps led the planner to the real cause ("clear the previous run's result when a new run starts"). That fix removed the previous `run-steps` when a run was rejected, and a later assertion in the same test failed. pytest stops a test at its first failure, so the base report could not show this one.
2. `--from studio_a_v014` (a copy of run 1) (`studio_a-20261211-111358`): **complete, acceptance PASS**, 23/23 including the regression tests for parts A and B. 1/1 features, 307 s, 6.2k fresh tokens.
- The evaluator was skipped in both runs (diff ≤ 150 lines), so the sandbox `allowLocalBinding` change is still not tested in a real session.
- **Next:** manual test of the studio. v0.15 candidate: when acceptance fails after features merge, plan again from the new failures within the same run, so the second run above becomes automatic.

### v0.14 manual test (studio_a, `python -m wfcore serve`, fixture invoice app)
A human recorded, approved, published and ran a workflow (`test1`, 8 steps, 4 required inputs, PIN marked sensitive) from the studio.
- Works: recording through the studio, compile (no background clicks, no extra navigate step, `{{supplier_name}}`), approve → publish, and runs with different suppliers (both `completed`).
- Gap 1: **a rejected run looks like nothing happened.** Leaving a required field empty gives a correct 422 (`missing required input 'invoice_number'`). The studio shows that message in the alert bar at the top of the page, off screen from the Run panel. The run status is cleared and the step list is empty. → Show the error inside the Run panel, check required fields before sending, and show a visible rejected status.
- Gap 2: **redacting secrets corrupts error text and leaks the secret.** With `approval_pin = "p"`, a step error read `Ex{{approval_pin}}ectedResultError: ... ex{{approval_pin}}ected result not met`. Redaction replaces the value wherever it appears in the text, which mangles messages and shows which characters the secret contains. → Redact only where the value was actually used, never by text search over messages.
- Gap 3: **the API accepts an empty string for a required input.** `"invoice_number": ""` starts the run, and it fails at Save after the 30 s expected-result timeout. → Treat an empty string as missing (422).
**Next:** studio_b fixes gaps 1 to 3, with acceptance tests.
