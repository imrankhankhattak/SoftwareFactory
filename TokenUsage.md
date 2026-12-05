# Token usage per factory run

One row per run, appended automatically by the orchestrator (`factory/usage.py`).
**Fresh** = input + output tokens: what `max_tokens_per_run` caps. Cache tokens are listed
separately. **Weekly** = account-wide 7-day utilization at the start → end of the run (whole
percents, includes other usage on the account).

| Run | Version | Spec | Status | Accept | Workers | Features | Time (s) | In | Out | Cache read | Cache write | Fresh | Weekly | Note |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
