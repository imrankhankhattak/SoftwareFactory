"""AC-06: workflows are checked against a formal, versioned JSON Schema."""
import copy

import pytest

EXAMPLE = {
    "workflow_id": "invoice_processing_001", "name": "Process Supplier Invoice", "version": 1,
    "status": "pending_review", "description": "Processes a supplier invoice",
    "inputs": [{"name": "supplier_name", "type": "string", "required": True},
               {"name": "invoice_number", "type": "string", "required": True},
               {"name": "invoice_amount", "type": "number", "required": True}],
    "execution_settings": {"browser": "chromium", "timeout_seconds": 30, "max_retries": 2,
                           "require_step_validation": True},
    "steps": [
        {"id": "step_001", "name": "Open accounting application", "action": "navigate",
         "target": {"url": "https://example.com"}, "expected_result": {"url_contains": "example.com"}},
        {"id": "step_002", "name": "Open invoices", "action": "click",
         "target": {"role": "link", "text": "Invoices"},
         "expected_result": {"element_visible": "New Invoice"}},
        {"id": "step_003", "name": "Enter supplier name", "action": "input",
         "target": {"role": "textbox", "label": "Supplier"}, "value": "{{supplier_name}}",
         "expected_result": {"value_matches": "{{supplier_name}}"}},
    ],
}


def test_schema_is_versioned():
    from wfcore.schema import SCHEMA_VERSION, WORKFLOW_SCHEMA
    assert SCHEMA_VERSION == "1.0"
    assert "2020-12" in WORKFLOW_SCHEMA["$schema"]


def test_example_validates():
    from wfcore.schema import validate
    assert validate(copy.deepcopy(EXAMPLE)) == []


def _broken(mutate):
    wf = copy.deepcopy(EXAMPLE)
    mutate(wf)
    return wf


BROKEN = {
    "no_steps": lambda wf: wf.update(steps=[]),
    "bad_action": lambda wf: wf["steps"][1].update(action="fly"),
    "input_without_value": lambda wf: wf["steps"][2].pop("value"),
    "version_zero": lambda wf: wf.update(version=0),
    "bad_status": lambda wf: wf.update(status="ready"),
    "bad_input_name": lambda wf: wf["inputs"][0].update(name="Supplier Name"),
    "bad_step_id": lambda wf: wf["steps"][0].update(id="first"),
    "duplicate_step_id": lambda wf: wf["steps"][1].update(id="step_001"),
    "undeclared_variable": lambda wf: wf["steps"][2].update(value="{{vendor}}"),
    "empty_target": lambda wf: wf["steps"][1].update(target={}),
}


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_broken_workflows_fail(case):
    from wfcore.schema import validate
    errors = validate(_broken(BROKEN[case]))
    assert isinstance(errors, list) and errors, case
