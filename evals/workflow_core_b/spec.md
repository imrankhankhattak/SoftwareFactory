# wfcore, part B: review, approve, publish, execute, API

This repo already holds `wfcore` part A: errors, coords, store, recorder, observe, compiler and schema. Keep every part-A interface and behaviour working. Part B adds workflow review and versioning, a Playwright executor and a FastAPI app. Allowed dependencies are `jsonschema`, `playwright` (sync API), `fastapi`, `httpx`, `uvicorn` and the standard library. No LLM calls.

## Errors: add to `wfcore/errors.py`
- `ValidationError(ValueError)`, with `.errors: list[str]`.
- `NotExecutableError(InvalidStateError)`.
- `InputError(ValueError)`.
- `AmbiguousTargetError(Exception)`, `TargetNotFoundError(Exception)` and `HumanRequiredError(Exception)`.

## Repository: `wfcore/repo.py`
`WorkflowRepo(db_path)` keeps workflow versions, approvals, an audit history and executions in SQLite. It may share one database file with part A's `Store`, and it has `close()`. Every write is committed immediately, and reopening the file shows the same data. Several `WorkflowRepo` and `Store` objects may be open on one file at once, so never cache rows in memory: every read goes to the database. An unknown `wf_id` raises `KeyError` from every method. `user` arguments are plain strings.

**Status rule:** a step's target is *resolvable* when it has a non-empty value for at least one of `role`, `label`, `text`, `selector`, `url` or `attributes`; `wait` and `assert` steps are always resolvable. The repo computes the status of every draft it writes: `needs_correction` if any step's target is not resolvable, otherwise `pending_review`.

- `save_draft(workflow, user) -> wf_id` stores the workflow as version 1 and recomputes its status. Calling it again with an existing `workflow_id` raises `ValueError`. An invalid workflow (one for which `schema.validate` returns errors) raises `ValidationError` and stores nothing.
- `get(wf_id, version=None) -> dict` returns a deep copy of the workflow, the latest version by default.
- `versions(wf_id) -> list[dict]` returns `{"version", "status", "checksum", "approved_by", "approved_at"}` per version, oldest first. Unapproved versions have `None` in the last three.
- **Edits** apply to the latest version and return the edited workflow:
  - `edit_step(wf_id, step_id, changes, user)` replaces the step's top-level keys listed in `changes`. A `target` in `changes` replaces the whole target. `id` cannot be changed (`ValueError`).
  - `delete_step(wf_id, step_id, user)`.
  - `add_step(wf_id, step, user, after=None)` inserts the step after the step with id `after`, or at the end. The new step gets the id `step_NNN` with NNN = (highest existing number) + 1, whatever id it was given.
  - `reorder(wf_id, step_ids, user)`. `step_ids` must be a permutation of the current ids (`ValueError` otherwise).
  - An unknown `step_id` raises `KeyError`. The edited workflow must still validate. If it does not, raise `ValidationError` and change nothing.
  - If the latest version is `pending_review` or `needs_correction`, the edit changes it in place. If it is `approved`, `published` or `archived`, the edit makes a new version n+1 (a copy with the edit applied, `version` = n+1). The old version is never modified. Either way the status of the edited version is recomputed, and the history logs one `edited` entry per call.
- `approve(wf_id, user) -> {"version", "checksum", "approved_by", "approved_at"}` approves the latest version. It must be `pending_review` (`InvalidStateError` otherwise). `approved_at` is an ISO-8601 UTC string. The `checksum` is the sha256 hex of `json.dumps(wf_without_status, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`, where `wf_without_status` is the workflow without its `status` key. The status becomes `approved`.
- `publish(wf_id, user) -> dict` publishes the latest version, which must be `approved` (`InvalidStateError` otherwise). Any previously published version of the workflow becomes `archived`, so at most one version is ever `published`; the history logs `archived` before `published`.
- `published(wf_id) -> dict` returns the published version's workflow, or raises `NotExecutableError` if none is published.
- `verify(wf_id, version) -> bool` recomputes an approved, published or archived version's checksum and compares it with the stored one.
- `history(wf_id) -> list[dict]` returns `{"at", "user", "action", "version", "detail"}` entries, oldest first. `action` is one of `created`, `edited`, `approved`, `published` and `archived`.
- `execution(execution_id) -> dict` and `executions(wf_id) -> list[dict]` (oldest first) return stored executions.

## Executor: `wfcore/executor.py`
`resolve(page, target, inputs, timeout_s) -> Locator` finds the element for a step's target. Before matching, it replaces every `{{name}}` in the target's string values (including nested `option` dicts) with `inputs[name]`. Only **visible** elements count. It tries these strategies in order (§9.5), and the **first strategy that matches at least one element decides**:
1. `role` + `name`: `page.get_by_role(role, name=name, exact=True)`.
2. `label`: `page.get_by_label(label, exact=True)`.
3. `attributes`: `data-testid`, then `id`, then `name`, then `data-action`, each as an exact attribute selector.
4. `text`: `page.get_by_text(text, exact=True)`.
5. `selector`: `page.locator(selector)`.

If the deciding strategy matches exactly one element, return it. If it matches more than one, raise `AmbiguousTargetError`: never guess, never click. If the target has no usable strategy (for example, only `coords`), raise `HumanRequiredError` at once. If nothing matches, poll every 100 ms and raise `TargetNotFoundError` after `timeout_s`.

`execute(repo, wf_id, inputs, page, user="system", should_cancel=None) -> dict` runs the **published** version (`NotExecutableError` if there is none, even when a newer draft exists) and returns the execution record. It stores the record in `repo` before returning.
- **Inputs:** a missing required input raises `InputError` before any step runs. A `number` input must parse as a float (`InputError` otherwise). Values are substituted into `value`, `target`, `option` and `expected_result`.
- **Actions:**
  - `navigate`: `page.goto(target.url)`.
  - `click`: click the resolved element.
  - `input`: `fill` the value.
  - `select`: `select_option(label=value)`.
  - `search_select`: fill the textbox with the value, then resolve the `option` target with the same rules and click it.
  - `wait`: wait `target.ms` milliseconds.
  - `assert`: only the expected result is checked.
- **Expected results** are checked after the action, polling until the step timeout:
  - `url_contains`: the page URL contains the string.
  - `element_visible` / `text_visible`: that exact text is visible on the page.
  - `value_matches`: the resolved element's input value equals the string.
  - Other keys are ignored.
- **Step timeout:** the step's `timeout_seconds`, otherwise `execution_settings.timeout_seconds`, otherwise 30.
- **Step outcomes:** each step gets a log entry `{"step_id", "status", "started_at", "ended_at", "error"}` with `status` one of `passed`, `failed`, `skipped`:
  - `AmbiguousTargetError` or `HumanRequiredError`, or an expected result that is not met: the step `failed` and the execution status is `requires_human_intervention`.
  - `TargetNotFoundError` or any other error: the step `failed` and the execution status is `failed`. A step with `optional: true` is `skipped` instead, and the run goes on.
  - After a failure, every remaining step is logged as `skipped` and nothing more is done on the page.
  - `should_cancel()` is checked before each step. If it returns true, that step and the rest are `skipped` and the execution status is `cancelled`.
  - If every step passed or was skipped as optional, the status is `completed`.
- **Record:** `{"execution_id", "workflow_id", "version", "status", "user", "inputs", "steps", "started_at", "ended_at"}`. In `inputs`, a sensitive input's value is the string `"***"`. The value of a sensitive input must never appear in the record, in an error message or in the database file. Error messages name the `{{variable}}`, not its value.

## API: `wfcore/api.py`
`create_app(db_path) -> FastAPI` uses `Store(db_path)` and `WorkflowRepo(db_path)` on the same file. FastAPI runs sync endpoints in a thread pool, so both classes must work from several threads: open SQLite with `check_same_thread=False` and serialise access with a lock. Change part A's `Store` if needed.

| Method and path | Body | Returns |
|---|---|---|
| POST `/sessions` | `{"name"}` | `{"session_id", "state"}` |
| POST `/sessions/{sid}/{start,pause,resume,stop,finalize}` | | `{"state"}` |
| POST `/sessions/{sid}/events` | an event dict | `{"event_id"}` |
| GET `/sessions/{sid}/events` | | list of events |
| POST `/sessions/{sid}/compile` | `{"name", "user"}` | compiler output; the workflow is saved with `save_draft` and the response `workflow` is the stored one |
| GET `/workflows/{wf_id}` | `?version=n` optional | workflow |
| GET `/workflows/{wf_id}/versions` | | versions list |
| PATCH `/workflows/{wf_id}/steps/{step_id}` | `{"changes", "user"}` | workflow |
| DELETE `/workflows/{wf_id}/steps/{step_id}?user=u` | | workflow |
| POST `/workflows/{wf_id}/steps` | `{"step", "after", "user"}` | workflow |
| POST `/workflows/{wf_id}/approve` | `{"user"}` | approval |
| POST `/workflows/{wf_id}/publish` | `{"user"}` | workflow |
| GET `/workflows/{wf_id}/history` | | history list |
| POST `/workflows/{wf_id}/executions` | `{"inputs", "user"}` | execution record |
| GET `/workflows/{wf_id}/executions` | | list |
| GET `/executions/{execution_id}` | | execution record |

- `compile` requires the session to be `READY_FOR_REVIEW` (409 otherwise).
- An execution launches its own headless Chromium (`sync_playwright`, a new context with viewport 1280×800), runs `execute`, and closes it.
- **Errors:** `KeyError` → 404; `InvalidStateError` (including `ImmutableError` and `NotExecutableError`) → 409; `ValidationError` and `InputError` → 422; any other `ValueError` → 400. The body is `{"detail": str}`.
- Also `app = create_app(os.environ.get("WFCORE_DB", "wfcore.db"))` is created lazily on first import of `app`, so `uvicorn wfcore.api:app` works.

## Your own tests
Add pytest tests in `tests/` for the repo, executor and API. Any browser test runs Chromium headless and serves its own HTML on `$FACTORY_PORT`.
