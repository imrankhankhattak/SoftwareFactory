# wfcore, part A: record, observe, compile

A Python 3.10+ package `wfcore/` that records a person using a web app in Chromium, turns the raw events into logical actions, and compiles them into a schema-valid workflow JSON with readable instructions. Part B (a later run) adds review, approval and execution. Allowed dependencies are `jsonschema`, `playwright` (sync API) and the standard library. `init.sh` must run `python -m playwright install chromium`. No LLM calls.

## Errors: `wfcore/errors.py`
`InvalidStateError(Exception)` and `ImmutableError(InvalidStateError)`.

## Coordinates: `wfcore/coords.py`
`normalize(x, y, width, height) -> {"x", "y", "system": "normalized", "reference_width": width, "reference_height": height}`, where x and y are `x/width` and `y/height` rounded to 4 decimal places. For example, `normalize(1800, 900, 1920, 1080)` gives x 0.9375 and y 0.8333. `denormalize(c, width, height) -> (x, y)` rounds to ints.

## Event dict (the recorder produces it, the store keeps it)
`{"type": "click"|"input"|"change"|"navigate"|"annotation", "timestamp": epoch ms (float), "url": str, "value": str|None, "coords": normalized|None, "viewport": {"width","height"}|None, "screenshot": absolute path|None, "target": {"tag","role","name","label","text","selector","input_type","attributes": {id, name, type, data-*, autocomplete}}|None}`. The store adds `event_id` (str), `session_id` and `seq` (1, 2, 3 … per session).

## Store: `wfcore/store.py`
`Store(db_path)` is backed by SQLite. Every write is committed immediately, so a `kill -9` loses nothing that was already acknowledged. It has `close()`.
- `create_session(name="") -> session_id`. The new session's state is `IDLE`.
- State changes: `start` (IDLE→RECORDING), `pause` (RECORDING→PAUSED), `resume` (PAUSED→RECORDING), `stop` (RECORDING or PAUSED→PROCESSING) and `finalize` (PROCESSING→READY_FOR_REVIEW). Any other transition raises `InvalidStateError`. `state(sid) -> str`. An unknown session id raises `KeyError` from every method.
- `discard(sid)` deletes the session and its events. It is allowed in any state except READY_FOR_REVIEW, where it raises `ImmutableError`.
- `add_event(sid, event) -> event_id` works only in RECORDING. In READY_FOR_REVIEW it raises `ImmutableError`; in any other state it raises `InvalidStateError`.
- `annotate(sid, text)` stores an `annotation` event (RECORDING or PAUSED).
- `events(sid) -> list[dict]` returns the events in `seq` order.
- **Sensitive values:** if `target.input_type == "password"`, or `attributes.autocomplete` contains "password" or "one-time-code", or `attributes["data-sensitive"] == "true"`, the store saves `value` as `{"masked": true, "sha256": <hex of the raw value>}`. The plaintext value must never be written to the database file (check this in your tests).

## Recorder: `wfcore/recorder.py`
`record(page, store, session_id, screenshot_dir) -> Recorder` and `Recorder.stop()`.
- It installs a listener on the page's context with `add_init_script` and `expose_binding`, so recording survives navigation. It also installs on the current page.
- It captures `click`, `input` and `change` DOM events, with x and y in viewport pixels, and a `navigate` event for every main-frame navigation.
- Targets are filled in by JS:
  - `role`: the explicit `role` attribute, otherwise implicit (`a[href]`→link, button→button, text/number/password input→textbox, select→combobox, textarea→textbox).
  - `name`: aria-label, then the associated `<label>` text, then trimmed textContent, then placeholder.
  - `label`, `text`, `input_type`, and the attributes listed above.
  - `selector`: a CSS path.
- Every click, input and change event gets a PNG screenshot saved in `screenshot_dir`.
- Events are dropped, not queued, while the store state is not RECORDING.
- **Order trap:** while the sync API waits for a screenshot, Playwright still delivers the `framenavigated` event, so a click's navigation can be stored before the click itself. Store each DOM event first (decide the screenshot path in advance), then take the screenshot. Stored order must match real order, and timestamps must not decrease. The binding callback can also be re-entered while a screenshot is still running, and overlapping screenshots fail. Queue the paths and let the outer call take them all. A screenshot taken during a navigation can take a while, so `stop()` returns only after every stored event's screenshot file exists (wait up to 10 s). Inside the callback, a screenshot taken during a navigation can hang until the page closes. Give it a short timeout (1.5 s), and have `stop()` retake any that failed.

## Observation: `wfcore/observe.py`
`identify(target) -> (method, confidence)` checks, in order:
1. `"role"` 0.95 when both role and name are present.
2. `"attribute"` 0.9 for a stable `id`, `name`, `data-testid` or `data-action`. An id is not stable if it contains 3 or more consecutive digits.
3. `"text"` 0.8 for a label or text.
4. `"selector"` 0.6.
5. `"coordinates"` 0.3.
6. Otherwise `(None, 0.0)`.

`group(events) -> list[Action]`. An Action is `{"action", "target", "value", "option", "event_ids", "url_before", "url_after", "confidence", "recognition_methods"}`, where `target` has `method` and `confidence` added. The rules are applied to events in seq order, and annotations are ignored:
1. A `navigate` event that comes within 1500 ms after a click becomes that click's `url_after`. Any other `navigate` event is its own `navigate` action with `target {"url"}`.
2. Consecutive `input` events on the same selector make one `input` action with the last value. A click on the same selector just before them is folded in.
3. An `input` action followed by a click on a `role == "option"` element becomes one `search_select` action. Its `target` is the textbox, `value` is the typed text, and `option` is the option's target.
4. A `change` event on a combobox makes a `select` action, and a click on it just before is folded in. `change` events on textboxes are dropped.
5. Two identical clicks within 500 ms collapse into one.

## Compiler: `wfcore/compiler.py`
`compile(events, name="Recorded workflow", workflow_id=None, llm_hook=None) -> {"workflow", "instructions", "warnings"}`. It is deterministic: the same events give the same output.
- **Steps:** one step per action. Ids are `step_001`, `step_002`, …. Each step has `name`, `action` and `target` (without `url_before`); `option` is kept for search_select.
- **Expected results:** a click with `url_after` gets `expected_result {"url_contains": <path of url_after without query>}`, and a navigate step gets `{"url_contains": <its path>}`.
- **Inputs:** every input, select and search_select step becomes a workflow input. The input's name is the label in snake_case (for example "Supplier name" becomes `supplier_name`), with `_2` and so on appended for duplicates. Its type is `number` for `input_type` number, `date` for date, and `string` otherwise. Inputs are `required: true` and have a description.
- The step's `value` is `"{{name}}"` and its `expected_result` is `{"value_matches": "{{name}}"}`. For a search_select whose option name equals the typed value, the option's name becomes `"{{name}}"` too.
- **Sensitive values:** a masked value makes the input `sensitive: true`. Neither the hash nor the value goes into the workflow.
- **Warnings** are `{"code", "step_id", "severity": "error"|"warning", "message"}`:
  - `MISSING_TARGET` (error): the method is coordinates or None.
  - `LOW_CONFIDENCE` (warning): confidence is below 0.7.
  - `MISSING_EXPECTED_RESULT` (warning): a click without one.
  - `SENSITIVE_DATA` (warning).
  - `LLM_REJECTED` (warning): `llm_hook(workflow, events)` returned an invalid workflow. The deterministic one is kept.
- **Workflow:** `workflow_id` defaults to `"wf_"` plus the first 12 hex characters of the sha256 of the event ids. `version` is 1. `status` is `needs_correction` if there is any error warning, otherwise `pending_review`. `execution_settings` is `{"browser": "chromium", "timeout_seconds": 30, "max_retries": 2, "require_step_validation": true}`.
- **Instructions:** one string per step, starting with `STEP n:`, that names the target and any `{{variable}}`.

## Schema: `wfcore/schema.py`
`SCHEMA_VERSION = "1.0"`, plus `WORKFLOW_SCHEMA` (JSON Schema draft 2020-12) and `validate(wf) -> list[str]`, which returns error messages and an empty list when the workflow is valid.
- **Required fields:** workflow_id, name, version (int ≥ 1), status, inputs, steps (at least 1). Status is one of draft, processing, pending_review, needs_correction, approved, published, archived.
- **Inputs:** `{name: ^[a-z][a-z0-9_]*$, type: string|number|integer|boolean|date|file|select, required, description?, default?, sensitive?, options?}`.
- **Steps:**
  - Required: `id ^step_\d{3}$`, `name`, `action` (navigate, click, input, select, search_select, wait, assert), and `target` (an object with at least 1 property).
  - `input`, `select` and `search_select` also require `value`.
  - Optional: `expected_result`, `timeout_seconds`, `retry {max_attempts, delay_ms}`, `on_error` (stop, continue, retry), `optional`, `condition`, `preconditions`, `wait_for`, `description`, `option`.
- **Checks beyond the schema:** step ids are unique, and every `{{x}}` anywhere refers to a declared input.
- **The example must pass:** this workflow must validate:
`{"workflow_id":"invoice_processing_001","name":"Process Supplier Invoice","version":1,"status":"pending_review","description":"Processes a supplier invoice","inputs":[{"name":"supplier_name","type":"string","required":true},{"name":"invoice_number","type":"string","required":true},{"name":"invoice_amount","type":"number","required":true}],"execution_settings":{"browser":"chromium","timeout_seconds":30,"max_retries":2,"require_step_validation":true},"steps":[{"id":"step_001","name":"Open accounting application","action":"navigate","target":{"url":"https://example.com"},"expected_result":{"url_contains":"example.com"}},{"id":"step_002","name":"Open invoices","action":"click","target":{"role":"link","text":"Invoices"},"expected_result":{"element_visible":"New Invoice"}},{"id":"step_003","name":"Enter supplier name","action":"input","target":{"role":"textbox","label":"Supplier"},"value":"{{supplier_name}}","expected_result":{"value_matches":"{{supplier_name}}"}}]}`

## Your own tests
Add pytest tests in `tests/`. Any browser test runs Chromium headless and serves its own HTML on `$FACTORY_PORT`.
