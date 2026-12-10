"""AC-06, AC-07: a real recording compiles to the expected logical workflow."""
import copy

import pytest

EXPECTED = [  # (action, role, name)
    ("navigate", None, None),
    ("click", "link", "Invoices"),
    ("click", "button", "New Invoice"),
    ("search_select", "textbox", "Supplier name"),
    ("input", "textbox", "Invoice number"),
    ("input", "textbox", "Invoice amount"),
    ("input", "textbox", "Approval PIN"),
    ("click", "button", "Save"),
]


@pytest.fixture(scope="module")
def compiled(recorded):
    from wfcore.compiler import compile
    store, sid, _, _ = recorded
    return compile(store.events(sid), name="Process invoice")


def test_steps_reconstructed(compiled):
    steps = compiled["workflow"]["steps"]
    got = [(s["action"], s["target"].get("role"), s["target"].get("name")) for s in steps]
    assert got == EXPECTED
    assert [s["id"] for s in steps] == [f"step_{i:03d}" for i in range(1, 9)]


def test_schema_valid_and_status(compiled):
    from wfcore.schema import validate
    wf = compiled["workflow"]
    assert validate(wf) == []
    assert wf["version"] == 1 and wf["status"] == "pending_review"
    assert wf["workflow_id"].startswith("wf_")


def test_inputs_detected(compiled):
    inputs = {i["name"]: i for i in compiled["workflow"]["inputs"]}
    assert set(inputs) == {"supplier_name", "invoice_number", "invoice_amount", "approval_pin"}
    assert inputs["invoice_amount"]["type"] == "number"
    assert inputs["supplier_name"]["type"] == "string"
    assert inputs["approval_pin"].get("sensitive") is True
    assert all(i["required"] is True for i in inputs.values())


def test_parameterised_values(compiled):
    steps = {s["target"].get("name"): s for s in compiled["workflow"]["steps"]}
    sup = steps["Supplier name"]
    assert sup["value"] == "{{supplier_name}}"
    assert sup["option"]["role"] == "option"
    assert sup["expected_result"] == {"value_matches": "{{supplier_name}}"}
    assert steps["Invoice number"]["value"] == "{{invoice_number}}"


def test_supplier_option_parameterised_when_typed_full_name(browser, app_url, tmp_path):
    from conftest import perform_invoice
    from wfcore.compiler import compile
    from wfcore.recorder import record
    from wfcore.store import Store
    store = Store(str(tmp_path / "w.db"))
    sid = store.create_session()
    store.start(sid)
    ctx = browser.new_context()
    page = ctx.new_page()
    rec = record(page, store, sid, str(tmp_path))
    perform_invoice(page, app_url, supplier_query="Delta Metals", supplier="Delta Metals")
    rec.stop()
    ctx.close()
    step = next(s for s in compile(store.events(sid))["workflow"]["steps"]
                if s["action"] == "search_select")
    assert step["option"]["name"] == "{{supplier_name}}"


def test_expected_results(compiled):
    steps = compiled["workflow"]["steps"]
    assert steps[0]["expected_result"]["url_contains"].endswith("index.html")
    assert steps[1]["expected_result"] == {"url_contains": "/invoices.html"}
    assert steps[2]["expected_result"] == {"url_contains": "/new.html"}
    assert steps[7]["expected_result"] == {"url_contains": "/saved.html"}


def test_no_secrets_in_workflow(compiled):
    import json

    from conftest import SECRET_PIN
    blob = json.dumps(compiled)
    assert SECRET_PIN not in blob and "sha256" not in blob


def test_warnings_and_instructions(compiled):
    codes = {(w["code"], w["severity"]) for w in compiled["warnings"]}
    assert ("SENSITIVE_DATA", "warning") in codes
    assert not any(sev == "error" for _, sev in codes)
    ins = compiled["instructions"]
    assert len(ins) == 8 and ins[0].startswith("STEP 1:")
    assert "Invoices" in ins[1] and "{{supplier_name}}" in ins[3]


def test_deterministic(recorded, compiled):
    from wfcore.compiler import compile
    store, sid, _, _ = recorded
    assert compile(store.events(sid), name="Process invoice") == compiled


def test_missing_target_is_error(recorded):
    from wfcore.compiler import compile
    store, sid, _, _ = recorded
    events = copy.deepcopy(store.events(sid))
    click = next(e for e in events if e["type"] == "click")
    click["target"] = {"tag": "div", "role": None, "name": None, "label": None, "text": None,
                       "selector": None, "input_type": None, "attributes": {}}
    out = compile(events)
    assert any(w["code"] == "MISSING_TARGET" and w["severity"] == "error"
               for w in out["warnings"])
    assert out["workflow"]["status"] == "needs_correction"


def test_llm_hook_invalid_output_rejected(recorded, compiled):
    from wfcore.compiler import compile
    store, sid, _, _ = recorded
    out = compile(store.events(sid), name="Process invoice",
                  llm_hook=lambda wf, ev: {"broken": True})
    assert out["workflow"] == compiled["workflow"]
    assert any(w["code"] == "LLM_REJECTED" for w in out["warnings"])


def test_grouping_rules():
    from wfcore.observe import group

    def t(role, name, sel, **kw):
        return {"tag": "x", "role": role, "name": name, "label": name, "text": name,
                "selector": sel, "input_type": kw.get("it"), "attributes": {}}
    tb = t("textbox", "City", "#city", it="text")
    ev = [
        {"event_id": "1", "seq": 1, "type": "navigate", "timestamp": 0, "url": "http://h/a", "target": None, "value": None},
        {"event_id": "2", "seq": 2, "type": "click", "timestamp": 100, "url": "http://h/a", "target": tb, "value": None},
        {"event_id": "3", "seq": 3, "type": "input", "timestamp": 200, "url": "http://h/a", "target": tb, "value": "P"},
        {"event_id": "4", "seq": 4, "type": "input", "timestamp": 300, "url": "http://h/a", "target": tb, "value": "Pa"},
        {"event_id": "5", "seq": 5, "type": "change", "timestamp": 350, "url": "http://h/a", "target": tb, "value": "Pa"},
        {"event_id": "6", "seq": 6, "type": "click", "timestamp": 400, "url": "http://h/a", "target": t("button", "Go", "#go"), "value": None},
        {"event_id": "7", "seq": 7, "type": "click", "timestamp": 450, "url": "http://h/a", "target": t("button", "Go", "#go"), "value": None},
        {"event_id": "8", "seq": 8, "type": "navigate", "timestamp": 900, "url": "http://h/b?q=1", "target": None, "value": None},
        {"event_id": "9", "seq": 9, "type": "navigate", "timestamp": 9000, "url": "http://h/c", "target": None, "value": None},
    ]
    acts = group(ev)
    assert [a["action"] for a in acts] == ["navigate", "input", "click", "navigate"]
    assert acts[1]["value"] == "Pa" and acts[1]["event_ids"] == ["2", "3", "4"]
    assert acts[2]["url_after"] == "http://h/b?q=1" and acts[2]["event_ids"] == ["6", "7", "8"]
    assert acts[1]["target"]["method"] == "role" and acts[1]["confidence"] == 0.95
