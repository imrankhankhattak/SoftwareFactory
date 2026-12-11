# Token usage per factory run

One row per run, appended automatically by the orchestrator (`factory/usage.py`).
**Fresh** = input + output tokens: what `max_tokens_per_run` caps. Cache tokens are listed
separately. **Weekly** = account-wide 7-day utilization at the start → end of the run (whole
percents, includes other usage on the account).

| Run | Version | Spec | Status | Accept | Workers | Features | Time (s) | In | Out | Cache read | Cache write | Fresh | Weekly | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| workflow_core_a-20261211-011241 | v0.10 | workflow_core_a | complete | PASS | 2 | 7/7 | 766 | 136 | 54,488 | 1,584,415 | 368,760 | 54,624 | 37% → 38% |  |
| workflow_core_b-20261211-013053 | v0.11 | workflow_core_b | complete | PASS | 2 | 6/6 | 736 | 100 | 40,415 | 1,483,652 | 219,732 | 40,515 | 39% → 40% |  |
| studio_a-20261211-032711 | v0.12 | studio_a | complete | FAIL | 2 | 6/6 | 843 | 126 | 46,798 | 1,898,284 | 307,306 | 46,924 | 42% → 44% |  |
| studio_a-20261211-033941 | v0.12 | studio_a | blocked | FAIL | 2 | 1/5 | 465 | 28 | 9,923 | 355,152 | 57,375 | 9,951 | 46% → 47% |  |
| studio_a-20261211-103811 | v0.13 | studio_a | blocked | FAIL | 2 | 1/2 | 560 | 124 | 36,736 | 1,825,966 | 232,735 | 36,860 | 53% → 54% |  |
| studio_a-20261211-104830 | v0.14 | studio_a | complete | FAIL | 2 | 1/1 | 314 | 26 | 6,790 | 326,876 | 47,310 | 6,816 | 55% → 55% |  |
| studio_a-20261211-111358 | v0.14 | studio_a | complete | PASS | 2 | 1/1 | 307 | 26 | 6,236 | 318,536 | 45,048 | 6,262 | 55% → 55% |  |
