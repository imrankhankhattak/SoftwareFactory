# Token usage per factory run

One row per run, appended automatically by the orchestrator (`factory/usage.py`).
**Fresh** = input + output tokens: what `max_tokens_per_run` caps. Cache tokens are listed
separately. **Weekly** = account-wide 7-day utilization at the start → end of the run (whole
percents, includes other usage on the account).

| Run | Version | Spec | Status | Accept | Workers | Features | Time (s) | In | Out | Cache read | Cache write | Fresh | Weekly | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| todo_cli-20261205-132818 | v0.2 | todo_cli | complete | PASS | 1 | 5/5 | 183 | n/a | n/a | n/a | n/a | n/a | n/a | first run; tokens not tracked yet |
| todo_cli-20261205-134615 | v0.5 | todo_cli | blocked | FAIL | 1 | 0/1 | 119 | 60 | 15,382 | 1,066,393 | 175,229 | 15,442 | 6% → 6% | blocked F1: user hooks denied Bash |
| todo_cli-20261205-134900 | v0.5.1 | todo_cli | blocked | FAIL | 1 | 1/2 | 91 | 58 | 11,231 | 499,120 | 79,874 | 11,289 | 6% → 7% | blocked F2: evaluator allowlist too narrow |
| todo_cli-20261205-135142 | v0.6 | todo_cli | complete | PASS | 1 | 5/5 | 103 | 76 | 10,884 | 629,943 | 112,854 | 10,960 | 7% → 7% | first complete run (sandbox was not actually wired) |
| todo_cli-20261205-142657 | v0.7-dev | todo_cli | blocked | FAIL | 2 | 3/6 | 99 | 88 | 14,176 | 803,147 | 217,472 | 14,264 | 8% → 9% | ref-guard bug rolled back other workers' merges |
| todo_cli-20261205-142908 | v0.7-dev | todo_cli | complete | FAIL | 2 | 6/6 | 107 | 100 | 14,553 | 987,853 | 191,287 | 14,653 | 9% → 9% | planner split app into modules; acceptance copies todo.py only |
| todo_cli-20261205-143730 | v0.7 | todo_cli | complete | PASS | 2 | 4/4 | 104 | 64 | 11,059 | 620,261 | 130,392 | 11,123 | 10% → 10% | single-file spec → planner ran features sequentially |
| todo_cli-20261205-145040 | v0.8 | todo_cli | complete | PASS | 2 | 5/5 | 209 | 80 | 12,203 | 780,468 | 160,044 | 12,283 | 10% → 11% | human approval d→y ×5; 89 s of 209 s waiting on prompts |
| todo_cli-baseline-20261205-150703 | baseline | todo_cli | complete | PASS | 1 | 1/1 | 18 | 8 | 2,517 | 74,868 | 14,356 | 2,525 | n/a | single agent, 1 session, 7 turns |
| todo_cli-20261205-151139 | v0.9 | todo_cli | complete | PASS | 2 | 5/5 | 36 | 18 | 4,591 | 161,892 | 41,891 | 4,609 | 12% → 12% | 2 batches, evaluator skipped ×2 (auto), Sonnet planner, --yes |
