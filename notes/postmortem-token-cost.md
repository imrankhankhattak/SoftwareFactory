# Postmortem input: why the factory used more tokens than a single agent would

Written 2026-12-05 after the v0.8 run, as an answer to: "a simple coding agent would have built
the todo app with far fewer tokens and in less time; explain."
Source run: `runs/todo_cli-20261205-145040.json` (v0.8, 2 workers, interactive, acceptance PASS).

## Short answer
For a ~100-line todo CLI, the factory costs more than it saves. Its per-session and per-check
overhead stays the same however small the app is, and it only pays off on work too large or
risky for one agent session.

## Where the tokens went (v0.8 run)
| Role | Sessions | Output | Context re-read (cache) |
|---|---|---|---|
| Planner (Opus) | 1 | 3.4k | 93k |
| Generators | 5 | 5.8k | 394k |
| Evaluators | 5 | 3.0k | 453k |
| **Total** | **11** | **12.2k** | **940k** |

Fresh tokens (new input plus output) were 12.3k, about 1% of the weekly limit and roughly
$0.94 at API prices. The large number is the 940k of cached context. Four causes:

1. **11 agent sessions, each starting from nothing.** Every session pays about 14.5k tokens up
   front for the system prompt, tool definitions, AGENTS.md, the spec and progress.md:
   11 × 14.5k ≈ 160k in cache writes alone. A single agent pays this once.
   (`setting_sources=[]` is already set, so user plugins and hooks are not the cause.)
2. **Each turn re-reads the whole context.** About 5 turns per session × 55–80k tokens each
   gives the 780k in cache reads. Cache reads cost about a tenth of normal input on the API,
   but they still add up.
3. **Checking cost more than building.** The evaluators re-read more context (453k) than the
   generators (394k). In this run they gave 5/5 every time and found nothing, so this spec got
   nothing back for that cost.
4. **Planning and coordination overhead.** An Opus planner, a features.json file, worktrees,
   and the gate run twice per feature (once before and once after rebasing). Parallelism gave
   nothing here: every feature touches `todo.py`, so they ran one after another.

**Time:** 209 s in total, of which 89 s was waiting at the human approval prompts. The machine
time was about 120 s.

## What a single agent would cost (estimate, before step 6a measured it)
One session, one 15k startup cost, about 10–15 turns, around 5k output and 250–350k of cache
reads. That's roughly 3× fewer tokens and about half the time. Its weakness is that nothing
independent checks its claim that the work is done.

## Why the factory exists anyway
The design follows Anthropic's planner/generator/evaluator harness and OpenAI's
harness-engineering pattern. It is built for specs that:
- don't fit in one context window (one long agent session degrades as its context fills up)
- need independent verification (an agent grading its own work tends to pass it)
- can run in parallel across separate files.

A todo CLI meets none of these. It's a test fixture chosen to debug the pipeline cheaply, not a
fair cost comparison.

## Real waste, whatever the spec
- **Running the evaluator when the gate already covers the spec.** Skip it or make it
  lightweight when the gate passes and the diff is small.
- **The fixed startup cost per session.** Batch small features that touch the same files into
  one session.

## Follow-ups (plan step 6)
- 6a. Single-agent baseline on the same spec and acceptance tests, logged in TokenUsage.md.
- 6b. Cost cuts: `evaluator_mode: always|auto`, batch features that touch the same files, Sonnet
  planner for small specs.
- 6c. A multi-file eval, so parallel speed-up can be measured.

## 6a result: measured baseline (2026-12-05)
`runs/todo_cli-baseline-20261205-150703.json`: one Sonnet session, same spec, gate and hidden
acceptance tests.

| | Factory v0.8 | Baseline | Factory ÷ baseline |
|---|---|---|---|
| Acceptance | PASS | PASS | |
| Agent sessions | 11 | 1 | 11× |
| Output tokens | 12,203 | 2,517 | 4.8× |
| Cache read + write | 940,512 | 89,224 | 10.5× |
| Machine time | ~120 s (209 s − 89 s human wait) | 18 s | ~6.7× |
| Cost (API-equivalent) | $0.94 | $0.09 | 10.4× |
| Code / tests | 95 lines, 14 tests | 74 lines, 7 tests | |

The earlier estimate (3× fewer tokens, half the time) was too generous to the factory. On this
spec the factory costs about 10× the context and 5× the output for the same acceptance result.
What it bought: twice as many tests, independent evaluation, and human approval per feature,
none of which changed the outcome here.

## 6b result: cost cuts (v0.9, 2026-12-05)
`runs/todo_cli-20261205-151139.json`: batching (2 sessions instead of 5), evaluator `auto`
(skipped on both), Sonnet planner.

| | Factory v0.8 | Factory v0.9 | Baseline |
|---|---|---|---|
| Sessions | 11 | 3 | 1 |
| Output tokens | 12,203 | 4,591 | 2,517 |
| Cache read + write | 940,512 | 203,783 | 89,224 |
| Machine time | ~120 s | 36 s | 18 s |
| Cost (API-equivalent) | $0.94 | $0.23 | $0.09 |

The remaining ~2.5× gap is the planner session plus one extra generator session. Most of the
saving came from fewer sessions and from skipping the evaluator, so on small diffs v0.9 checks
less before merging than v0.8 did.
