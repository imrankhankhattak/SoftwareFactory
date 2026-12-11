# wfcore studio, part A: record from the API, a web studio, a `serve` command

This repo already holds `wfcore` parts A and B: store, recorder, observe, compiler, schema, repo, executor and the FastAPI app. Keep every part-A and part-B interface and behaviour working. Their acceptance tests run again with this part. This part adds what a person needs to use the product without writing code:
1. Recording started and stopped through the API, in a real browser window.
2. A single-page web studio served by the API, for recording, review, approval, publishing and running.
3. Clear run errors.
4. Two compiler fixes found in manual testing.
5. A `python -m wfcore serve` command.

Allowed dependencies are `jsonschema`, `playwright` (sync API), `fastapi`, `httpx`, `uvicorn` and the standard library. The studio is one static HTML file with plain JavaScript and CSS: no npm, no build step, no CDN. No LLM calls.

## Recording through the API: `wfcore/live.py` and `wfcore/api.py`
`create_app(db_path, headless=None)`. With `headless=None`, the value comes from the environment: headless only when `WFCORE_HEADLESS=1`. Otherwise recording browsers are **visible** windows. Executions stay headless, as in part B.

A live recording owns one Chromium and runs on its **own thread**, because the Playwright sync API is bound to the thread that started it.
- The thread launches Chromium with `args=["--remote-debugging-port=<free port>"]`, opens a new context (viewport 1280×800) and a page. It attaches part A's `record(page, store, sid, screenshot_dir)` with `screenshot_dir = <directory of db_path>/screenshots/<sid>`, then calls `page.goto(url)`.
- **Event pump (required):** while the recording is live, the thread must keep calling `page.wait_for_timeout(50)` in a loop. The sync API only delivers binding callbacks and `framenavigated` events while its thread is inside a Playwright call. A thread that blocks (on an `Event.wait()`, a queue or `input()`) holds back every event until stop. Every event then gets nearly the same timestamp, a click's navigation becomes a separate `navigate` step and the screenshots show the wrong page. This exact bug happened in a manual test of part B. If the page or browser is closed by the user, the loop must not crash: it waits (with `time.sleep`) until stop is requested.
- On stop, the same thread calls `rec.stop()` and closes the browser. Then the session is moved `stop` → `finalize` (READY_FOR_REVIEW), compiled and saved with `repo.save_draft`.
- At most **one** live recording at a time. App shutdown (FastAPI lifespan) stops and closes any live recording browser.

| Method and path | Body | Returns |
|---|---|---|
| POST `/recordings` | `{"url", "name"}` | `{"session_id", "state": "RECORDING", "cdp_url"}` |
| GET `/recordings` | | live recordings: `[{"session_id", "name", "cdp_url", "event_count"}]` |
| GET `/recordings/{sid}` | | `{"session_id", "state", "event_count", "live": bool}` |
| POST `/recordings/{sid}/stop` | `{"name", "user"}` | same as part B's `/sessions/{sid}/compile`: compiler output whose `workflow` is the stored draft |
| GET `/workflows` | | `[{"workflow_id", "name", "version", "status"}]`, one per workflow (latest version), oldest workflow first |
| GET `/` | | the studio HTML page (`text/html`) |

- `POST /recordings` creates a session with that name, starts it, and returns only after the page has loaded `url` (so the first `navigate` event is stored). `url` must start with `http://` or `https://` (400 otherwise). It returns 409 while another recording is live.
- `cdp_url` is `http://127.0.0.1:<port>`: tests drive the recording browser with `playwright.chromium.connect_over_cdp(cdp_url)`.
- `POST /recordings/{sid}/stop`: 404 for an unknown session, 409 if that session is not a live recording (for example, a second stop). The `name` falls back to the session's name. It works even after the user closed the window: whatever was recorded gets compiled.
- `GET /recordings/{sid}` works for any session id (404 if unknown). `live` is true only while the browser thread runs.

## Clear run errors: `wfcore/executor.py`
A failed step's `error` must tell a person what to fix:
- It starts with the error class name and contains the step's `name`. For example: `TargetNotFoundError: Search and select Supplier name: no visible option matched {{supplier_name}}`.
- `TargetNotFoundError` and `AmbiguousTargetError` describe the target **as written in the workflow, before substitution**: role and name, else label, else text, else selector. For `search_select`, say whether the textbox or the **option** was not found. When that description contains a `{{variable}}`, the variable appears as written (`{{supplier_name}}`).
- An expected result that is not met says which check failed (`url_contains`, `text_visible`, …) with its unsubstituted value.
- Unchanged from part B: the value of a sensitive input never appears in an error, the record or the database file.

## Compiler fixes: `wfcore/observe.py` and `wfcore/compiler.py`
These come from a manual test with a real person, whose recording could not be replayed.
- **Background clicks are dropped.** Before grouping, `group()` ignores a `click` event whose target has no `role` and either has a container `tag` (`html`, `body`, `main`, `form`, `section`, `article`, `header`, `footer`, `nav`, `aside`, `fieldset`, `ul`, `ol`, `dl`, `table`, `thead`, `tbody`, `tr`) or a `text`/`name` longer than 80 characters. Such clicks land on a page or form background. Their target is the whole page's text, which no run can find again. A click on an element without a role but with short text (e.g. a clickable `div` "Open report") is kept.
- **A picked option always follows the input.** This replaces part A's rule "the option's name becomes `{{name}}` only when it equals the typed value". For every `search_select` step, `option` is `{"role": <the option's role, or "option">, "name": "{{name}}"}`, plus `tag` if known. The recorded text, selector, attributes and coordinates of the option are dropped, because they belong to one row of one search. A person who typed "Cob" and picked "Cobalt IT Services" gets a workflow that types and picks whatever `supplier_name` is given.

## The studio: `GET /`
One page, hash-routed. The tests drive it with Playwright by role, label and `data-testid`, so these are fixed. Use `fetch` against the API above and part B's API. When any call returns an error, show its `detail` in an element with `role="alert"`, and leave the page otherwise unchanged.

**Home (`#/`, also the empty hash)**
- Text inputs labelled `Start URL` and `Workflow name`, and a button `Start recording`.
- While a recording is live (including one started before the page loaded, found with `GET /recordings`):
  - an element with `data-testid="recording-status"` contains the word `Recording` and the event count, refreshed at least every 2 s;
  - a button `Stop and compile` stops the recording and then opens `#/workflows/<workflow_id>`.
- A `<table aria-label="Workflows">` with one row per workflow from `GET /workflows`: a link whose text is the workflow name (to `#/workflows/<id>`), the version and the status.

**Workflow (`#/workflows/<id>`)**
- `<h1>` with the workflow name. `data-testid="wf-status"` holds the latest version's status, exactly as stored. `data-testid="wf-version"` holds its number.
- A link `All workflows` back to `#/`.
- Steps: an `<ol>` with one `<li data-testid="step-<step_id>">` per step, in order. It shows the step's name, action and value (if any), plus buttons `Edit <step_id>` and `Delete <step_id>` (that exact accessible name, e.g. `Edit step_005`).
- **Edit** opens a form inside that `<li>`: an input `Step name`, an input `Step value` (only for steps that have a `value`) and a textarea `Target JSON` (the target object, pretty-printed). It also has buttons `Save step` and `Cancel`. `Save step` sends `PATCH …/steps/<step_id>` with `changes` holding `name`, `value` (if shown) and `target`. Target JSON that does not parse is shown as an alert and nothing is sent.
- **Delete** sends the DELETE after `window.confirm`.
- Compiler warnings, when the page was opened right after `Stop and compile`, go in a list with `data-testid="warnings"`, one `<li>` per warning message.
- Buttons `Approve` and `Publish` call the API. Afterwards, the status and history are refreshed.
- `data-testid="history"` is a list with one `<li>` per history entry, showing the action, the version and the user.
- **Run:** shown only when a version is published. One input per workflow input, labelled with the input's `name` exactly (e.g. `supplier_name`). It is `type="password"` when the input is `sensitive`. Then a button `Run`, disabled while the run is in progress.
  - When the run is done, `data-testid="run-status"` holds the execution `status` exactly, and `data-testid="run-steps"` has one `<li>` per step log entry with its step id, status and error.
  - A 4xx response (e.g. a missing input) goes in the alert.
- `data-testid="executions"`: a list of past executions of this workflow, one `<li>` each with its status.
- There is no login. The user sent to the API is the string `studio`.

## `python -m wfcore serve`
`python -m wfcore serve [--db PATH] [--host HOST] [--port PORT] [--headless]` runs uvicorn on `create_app(db, headless)`. The defaults are `wfcore.db`, `127.0.0.1` and `8000`, and headless comes from the environment unless `--headless` is given. It prints `wfcore studio: http://<host>:<port>/` once on start.

## Your own tests
Add pytest tests in `tests/` for the recording API, the error messages, the compiler fixes, the `serve` command and the studio. Update your part-A tests that expect the old option rule. Any browser test runs Chromium headless (`create_app(..., headless=True)`) and serves its own HTML on `$FACTORY_PORT` or a free port. To drive the studio in a browser, run the app with `uvicorn.Server` in a thread on a free port.
