"""Run errors say which step and which target failed, by variable name, never by secret value."""
import copy

import pytest
from conftest import SECRET_PIN, hand_workflow


def invoice_wf(app_url, wf_id):
    return {"workflow_id": wf_id, "name": "Invoice", "version": 1, "status": "pending_review",
            "inputs": [{"name": "supplier_name", "type": "string", "required": True},
                       {"name": "approval_pin", "type": "string", "required": True, "sensitive": True}],
            "execution_settings": {"browser": "chromium", "timeout_seconds": 2, "max_retries": 0,
                                   "require_step_validation": True},
            "steps": [
                {"id": "step_001", "name": "Open new invoice", "action": "navigate",
                 "target": {"url": f"{app_url}/new.html"}, "expected_result": {"url_contains": "new.html"}},
                {"id": "step_002", "name": "Search and select Supplier name", "action": "search_select",
                 "target": {"role": "textbox", "name": "Supplier name"}, "value": "{{supplier_name}}",
                 "option": {"role": "option", "name": "{{supplier_name}}"}},
                {"id": "step_003", "name": "Enter Approval PIN", "action": "input",
                 "target": {"label": "Approval PIN"}, "value": "{{approval_pin}}"},
                {"id": "step_004", "name": "Check the PIN field", "action": "assert",
                 "target": {"label": "Approval PIN"}, "expected_result": {"text_visible": "PIN {{approval_pin}} ok"}},
            ]}


@pytest.fixture
def run(tmp_path, page):
    from wfcore.executor import execute
    from wfcore.repo import WorkflowRepo
    repo = WorkflowRepo(str(tmp_path / "wf.db"))

    def go(wf, inputs):
        wf_id = repo.save_draft(copy.deepcopy(wf), "ana")
        repo.approve(wf_id, "ana")
        repo.publish(wf_id, "ana")
        return execute(repo, wf_id, inputs, page)
    yield go
    repo.close()
    assert SECRET_PIN not in (tmp_path / "wf.db").read_bytes().decode("latin-1")


def failed_step(ex):
    bad = [s for s in ex["steps"] if s["status"] == "failed"]
    assert len(bad) == 1, ex["steps"]
    return bad[0]


def test_unknown_option_names_step_option_and_variable(run, app_url):
    # new.html has no suggestion list, so the option never appears.
    ex = run(invoice_wf(app_url, "wf_opt"), {"supplier_name": "Nobody Inc", "approval_pin": SECRET_PIN})
    assert ex["status"] == "failed"
    step = failed_step(ex)
    assert step["step_id"] == "step_002"
    err = step["error"]
    assert err.startswith("TargetNotFoundError")
    assert "Search and select Supplier name" in err
    assert "option" in err.lower()
    assert "{{supplier_name}}" in err


def test_missing_plain_target_describes_it(run, app_url):
    wf = hand_workflow(app_url, wf_id="wf_missing", target={"role": "button", "name": "Archive everything"})
    ex = run(wf, {})
    err = failed_step(ex)["error"]
    assert err.startswith("TargetNotFoundError")
    assert "Click Invoices" in err and "Archive everything" in err


def test_ambiguous_target_names_step(run, app_url):
    wf = hand_workflow(app_url, wf_id="wf_amb", target={"selector": "h1, nav"})
    ex = run(wf, {})
    assert ex["status"] == "requires_human_intervention"
    err = failed_step(ex)["error"]
    assert err.startswith("AmbiguousTargetError") and "Click Invoices" in err


def test_expected_result_names_check_not_secret(run, app_url):
    wf = invoice_wf(app_url, "wf_exp")
    wf["steps"][1] = {"id": "step_002", "name": "Enter Supplier name", "action": "input",
                      "target": {"label": "Supplier name"}, "value": "{{supplier_name}}"}
    ex = run(wf, {"supplier_name": "Any New Supplier", "approval_pin": SECRET_PIN})
    assert ex["status"] == "requires_human_intervention"
    step = failed_step(ex)
    assert step["step_id"] == "step_004"
    err = step["error"]
    assert "Check the PIN field" in err and "text_visible" in err and "{{approval_pin}}" in err
    assert SECRET_PIN not in str(ex)
