# Token usage per factory run

One row per run, appended automatically by the orchestrator (`factory/usage.py`).
**Fresh** = input + output tokens: what `max_tokens_per_run` caps. Cache tokens are listed
separately. **Weekly** = account-wide 7-day utilization at the start → end of the run (whole
percents, includes other usage on the account).

| Run | Version | Spec | Status | Accept | Workers | Features | Time (s) | In | Out | Cache read | Cache write | Fresh | Weekly | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| workflow_core_a-20261211-011241 | v0.10 | workflow_core_a | complete | PASS | 2 | 7/7 | 766 | 136 | 54,488 | 1,584,415 | 368,760 | 54,624 | 37% → 38% |  |
| workflow_core_b-20261211-013053 | v0.11 | workflow_core_b | complete | PASS | 2 | 6/6 | 736 | 100 | 40,415 | 1,483,652 | 219,732 | 40,515 | 39% → 40% |  |
