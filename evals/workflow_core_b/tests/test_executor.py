"""Executor: target resolution, safety stops, logging and redaction (AC-10, AC-11, AC-13)."""
import json
import time

import pytest
from conftest import clicks, make_wf, publish


def go(page, app_url):
    page.goto(f"{app_url}/exec.html")


# --- resolve() ---------------------------------------------------------------

def test_resolve_role_first(page, app_url):
    from wfcore.executor import resolve
    go(page, app_url)
    loc = resolve(page, {"role": "button", "name": "Go", "text": "Other"}, {}, 2)
    assert loc.text_content().strip() == "Go"


def test_resolve_falls_through_strategies(page, app_url):
    from wfcore.executor import resolve
    go(page, app_url)
    loc = resolve(page, {"role": "button", "name": "Missing", "label": "Comment"}, {}, 2)
    assert loc.get_attribute("id") == "comment"
    loc = resolve(page, {"attributes": {"data-testid": "dt-btn", "id": "nothing"}}, {}, 2)
    assert loc.text_content().strip() == "Test id"
    loc = resolve(page, {"text": "Other"}, {}, 2)
    assert loc.evaluate("e => e.tagName") == "SPAN"
    loc = resolve(page, {"selector": "#go"}, {}, 2)
    assert loc.text_content().strip() == "Go"


def test_resolve_counts_only_visible(page, app_url):
    from wfcore.executor import resolve
    go(page, app_url)
    assert resolve(page, {"role": "button", "name": "Ghost"}, {}, 2).get_attribute("id") == "ghost"
    assert resolve(page, {"text": "Ghost"}, {}, 2).get_attribute("id") == "ghost"


def test_resolve_ambiguous_never_guesses(page, app_url):
    from wfcore.errors import AmbiguousTargetError
    from wfcore.executor import resolve
    go(page, app_url)
    with pytest.raises(AmbiguousTargetError):
        resolve(page, {"role": "button", "name": "Delete", "selector": "button.del:first-child"}, {}, 2)


def test_resolve_waits_then_times_out(page, app_url):
    from wfcore.errors import HumanRequiredError, TargetNotFoundError
    from wfcore.executor import resolve
    go(page, app_url)
    assert resolve(page, {"role": "button", "name": "Later"}, {}, 3).text_content() == "Later"
    t = time.monotonic()
    with pytest.raises(TargetNotFoundError):
        resolve(page, {"role": "button", "name": "Never"}, {}, 1)
    assert 0.9 <= time.monotonic() - t < 5
    t = time.monotonic()
    with pytest.raises(HumanRequiredError):
        resolve(page, {"coords": {"x": 0.1, "y": 0.1}}, {}, 5)
    assert time.monotonic() - t < 1, "no strategy: give up at once"


def test_resolve_substitutes_variables(page, app_url):
    from wfcore.executor import resolve
    go(page, app_url)
    assert resolve(page, {"role": "button", "name": "{{b}}"}, {"b": "Go"}, 2).get_attribute("id") == "go"


# --- execute() ---------------------------------------------------------------

def test_happy_path_and_record(repo, page, app_url):
    wf = make_wf(app_url, [
        {"action": "click", "target": {"role": "button", "name": "Go"}},
        {"action": "input", "target": {"label": "Comment"}, "value": "{{comment}}",
         "expected_result": {"value_matches": "{{comment}}"}},
        {"action": "select", "target": {"label": "Country"}, "value": "{{country}}"},
        {"action": "click", "target": {"attributes": {"data-testid": "dt-btn"}},
         "expected_result": {"element_visible": "Executor checks"}},
    ], [{"name": "comment", "type": "string", "required": True},
        {"name": "country", "type": "string", "required": True}])
    wf_id = publish(repo, wf)
    ex = execute_(repo, wf_id, {"comment": "hello", "country": "France"}, page, user="eve")
    assert ex["status"] == "completed"
    assert [s["status"] for s in ex["steps"]] == ["passed"] * 5
    assert [s["step_id"] for s in ex["steps"]] == [f"step_{i:03d}" for i in range(1, 6)]
    assert all(set(s) >= {"step_id", "status", "started_at", "ended_at", "error"} for s in ex["steps"])
    assert ex["workflow_id"] == wf_id and ex["version"] == 1 and ex["user"] == "eve"
    assert ex["inputs"] == {"comment": "hello", "country": "France"}
    assert page.input_value("#comment") == "hello" and page.input_value("#country") == "fr"
    assert clicks(page) == ["Go", "Test id"]
    assert repo.execution(ex["execution_id"]) == ex
    assert [e["execution_id"] for e in repo.executions(wf_id)] == [ex["execution_id"]]


def execute_(repo, wf_id, inputs, page, **kw):
    from wfcore.executor import execute
    return execute(repo, wf_id, inputs, page, **kw)


def test_only_published_runs(repo, page, app_url):
    from wfcore.errors import NotExecutableError
    wf = make_wf(app_url, [{"action": "click", "target": {"role": "button", "name": "Go"}}])
    wf_id = repo.save_draft(wf, "ana")
    with pytest.raises(NotExecutableError):
        execute_(repo, wf_id, {}, page)
    repo.approve(wf_id, "ana")
    with pytest.raises(NotExecutableError):
        execute_(repo, wf_id, {}, page)
    repo.publish(wf_id, "ana")
    repo.edit_step(wf_id, "step_002", {"target": {"text": "Other"}}, "ana")    # v2 draft
    ex = execute_(repo, wf_id, {}, page)
    assert ex["version"] == 1 and ex["status"] == "completed"
    assert clicks(page) == ["Go"], "the published v1 ran, not the v2 draft"


def test_inputs_checked_before_running(repo, page, app_url):
    from wfcore.errors import InputError
    wf = make_wf(app_url, [{"action": "input", "target": {"label": "Comment"}, "value": "{{n}}"}],
                 [{"name": "n", "type": "number", "required": True}])
    wf_id = publish(repo, wf)
    with pytest.raises(InputError):
        execute_(repo, wf_id, {}, page)
    with pytest.raises(InputError):
        execute_(repo, wf_id, {"n": "twelve"}, page)
    assert page.url == "about:blank", "no step may run before inputs are valid"
    assert execute_(repo, wf_id, {"n": "12.5"}, page)["status"] == "completed"


def test_ambiguous_target_stops_for_human(repo, page, app_url):
    wf = make_wf(app_url, [
        {"action": "click", "target": {"role": "button", "name": "Delete"}},
        {"action": "click", "target": {"role": "button", "name": "Go"}},
    ])
    ex = execute_(repo, publish(repo, wf), {}, page)
    assert ex["status"] == "requires_human_intervention"
    assert [s["status"] for s in ex["steps"]] == ["passed", "failed", "skipped"]
    assert ex["steps"][1]["error"]
    assert clicks(page) == [], "nothing is clicked after an ambiguous match"


def test_corrected_target_runs(repo, page, app_url):
    wf = make_wf(app_url, [{"action": "click", "target": {"coords": {"x": 0.1, "y": 0.1}}}])
    wf["steps"].append({"id": "step_003", "name": "fixed later", "action": "assert", "target": {"ms": 1}})
    wf_id = repo.save_draft(wf, "ana")
    repo.edit_step(wf_id, "step_002", {"target": {"role": "button", "name": "Go"}}, "ana")
    publish_latest(repo, wf_id)
    assert execute_(repo, wf_id, {}, page)["status"] == "completed"


def publish_latest(repo, wf_id):
    repo.approve(wf_id, "ana")
    repo.publish(wf_id, "ana")


def test_failed_expected_result_stops(repo, page, app_url):
    wf = make_wf(app_url, [
        {"action": "click", "target": {"role": "button", "name": "Go"},
         "expected_result": {"url_contains": "saved.html"}, "timeout_seconds": 1},
        {"action": "click", "target": {"attributes": {"data-testid": "dt-btn"}}},
    ])
    ex = execute_(repo, publish(repo, wf), {}, page)
    assert ex["status"] == "requires_human_intervention"
    assert [s["status"] for s in ex["steps"]] == ["passed", "failed", "skipped"]
    assert clicks(page) == ["Go"]


def test_target_not_found_fails_and_optional_skips(repo, page, app_url):
    wf = make_wf(app_url, [
        {"action": "click", "target": {"role": "button", "name": "Nope"}, "optional": True},
        {"action": "click", "target": {"role": "button", "name": "Go"}},
        {"action": "click", "target": {"role": "button", "name": "Nope either"}},
        {"action": "click", "target": {"text": "Other"}},
    ], timeout=1)
    ex = execute_(repo, publish(repo, wf), {}, page)
    assert ex["status"] == "failed"
    assert [s["status"] for s in ex["steps"]] == ["passed", "skipped", "passed", "failed", "skipped"]
    assert clicks(page) == ["Go"]


def test_cancel(repo, page, app_url):
    wf = make_wf(app_url, [{"action": "click", "target": {"role": "button", "name": "Go"}},
                           {"action": "click", "target": {"text": "Test id"}}])
    calls = []

    def should_cancel():
        calls.append(1)
        return len(calls) >= 3
    ex = execute_(repo, publish(repo, wf), {}, page, should_cancel=should_cancel)
    assert ex["status"] == "cancelled"
    assert [s["status"] for s in ex["steps"]] == ["passed", "passed", "skipped"]
    assert clicks(page) == ["Go"]


def test_sensitive_input_redacted(repo, page, app_url, tmp_path):
    from wfcore.repo import WorkflowRepo
    secret = "s3cr3t-Value-91"
    db = tmp_path / "sens.db"
    r = WorkflowRepo(str(db))
    wf = make_wf(app_url, [
        {"action": "input", "target": {"label": "Secret"}, "value": "{{pin}}",
         "expected_result": {"value_matches": "{{pin}}"}},
        {"action": "input", "target": {"label": "Comment"}, "value": "{{pin}}",
         "expected_result": {"value_matches": "{{pin}}-not"}, "timeout_seconds": 1},
    ], [{"name": "pin", "type": "string", "required": True, "sensitive": True}])
    ex = execute_(r, publish(r, wf), {"pin": secret}, page)
    assert ex["status"] == "requires_human_intervention"
    assert page.input_value("#secret") == secret, "the real value is typed"
    assert ex["inputs"] == {"pin": "***"}
    dumped = json.dumps(ex) + json.dumps(r.execution(ex["execution_id"]))
    assert secret not in dumped
    r.close()
    assert secret.encode() not in db.read_bytes()
    for extra in (db.with_name(db.name + "-wal"), db.with_name(db.name + "-journal")):
        if extra.exists():
            assert secret.encode() not in extra.read_bytes()
