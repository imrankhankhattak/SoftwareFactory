"""§17.2 end to end through the API: record -> compile -> fix -> approve -> publish -> execute x20."""
import shutil
from urllib.parse import parse_qs, urlparse

import pytest
from conftest import REQUESTS, SECRET_PIN

SUPPLIERS = ["Acme Supplies", "Northwind Traders", "Blue River Foods", "Delta Metals",
             "Harbor Logistics", "Pine Office Goods", "Summit Paper", "Copper Line Tools", "Oak & Iron",
             "Bright Path Energy", "Granite Freight", "Silverleaf Catering", "Red Mesa Print",
             "Lakeside Cleaning", "Polar Cold Chain", "Sunrise Electric", "Meadow Seeds",
             "Atlas Packaging", "Cobalt IT Services", "Willow Furniture"]
CASES = [{"supplier_name": s, "invoice_number": f"INV-{2000 + i}", "invoice_amount": f"{10 + i * 7}.25",
          "approval_pin": f"pin-{i:02d}-xq{i * 31 % 97:02d}"} for i, s in enumerate(SUPPLIERS)]
STATE: dict = {}


@pytest.fixture(scope="module")
def api(recorded, tmp_path_factory):
    from fastapi.testclient import TestClient
    from wfcore.api import create_app
    db, sid = recorded
    work = tmp_path_factory.mktemp("e2e") / "e2e.db"
    shutil.copy(db, work)
    for ext in ("-wal", "-shm"):
        if db.with_name(db.name + ext).exists():
            shutil.copy(db.with_name(db.name + ext), work.with_name(work.name + ext))
    with TestClient(create_app(str(work))) as c:
        yield c, sid, work


def save_step(wf):
    hits = [s for s in wf["steps"] if s["action"] == "click" and s["target"].get("name") == "Save"]
    assert len(hits) == 1, "exactly one compiled step clicks Save"
    return hits[0]["id"]


def test_compile_fix_approve_publish(api):
    c, sid, _ = api
    out = c.post(f"/sessions/{sid}/compile", json={"name": "Process Supplier Invoice", "user": "ana"})
    assert out.status_code == 200, out.text
    wf = out.json()["workflow"]
    wf_id = wf["workflow_id"]
    assert wf["status"] == "pending_review"
    assert sorted(i["name"] for i in wf["inputs"]) == ["approval_pin", "invoice_amount", "invoice_number",
                                                      "supplier_name"]
    step = save_step(wf)
    # The reviewer first breaks the Save target (as a bad recording would) ...
    broken = c.patch(f"/workflows/{wf_id}/steps/{step}",
                     json={"changes": {"target": {"coords": {"x": 0.5, "y": 0.5}}}, "user": "ana"}).json()
    assert broken["status"] == "needs_correction"
    assert c.post(f"/workflows/{wf_id}/approve", json={"user": "carla"}).status_code == 409
    # ... then corrects it and adds a stronger check that uses the variables.
    fixed = c.patch(f"/workflows/{wf_id}/steps/{step}", json={"user": "ana", "changes": {
        "target": {"role": "button", "name": "Save"},
        "expected_result": {"url_contains": "number={{invoice_number}}"}}}).json()
    assert fixed["status"] == "pending_review"
    a = c.post(f"/workflows/{wf_id}/approve", json={"user": "carla"}).json()
    assert a["version"] == 1
    assert c.post(f"/workflows/{wf_id}/publish", json={"user": "dan"}).json()["status"] == "published"
    STATE["wf_id"] = wf_id


@pytest.mark.parametrize("case", CASES, ids=[c["invoice_number"] for c in CASES])
def test_execute_published(api, case):
    c, _, _ = api
    wf_id = STATE.get("wf_id") or pytest.fail("publish step failed")
    before = len(REQUESTS)
    r = c.post(f"/workflows/{wf_id}/executions", json={"inputs": case, "user": "runner"})
    assert r.status_code == 200, r.text
    ex = r.json()
    assert ex["status"] == "completed", [s for s in ex["steps"] if s["status"] != "passed"]
    assert all(s["status"] == "passed" for s in ex["steps"])
    assert ex["inputs"]["approval_pin"] == "***"
    assert case["approval_pin"] not in r.text
    saved = [p for p in REQUESTS[before:] if p.startswith("/saved.html?")]
    assert len(saved) == 1, "the run saved exactly one invoice"
    q = {k: v[0] for k, v in parse_qs(urlparse(saved[0]).query).items()}
    assert q == {"number": case["invoice_number"], "supplier": case["supplier_name"],
                 "amount": case["invoice_amount"], "pin_len": str(len(case["approval_pin"]))}
    assert c.get(f"/executions/{ex['execution_id']}").json() == ex


def test_history_and_no_secrets_on_disk(api):
    c, _, db = api
    wf_id = STATE.get("wf_id") or pytest.fail("publish step failed")
    exs = c.get(f"/workflows/{wf_id}/executions").json()
    assert len(exs) == len(CASES) and all(e["status"] == "completed" for e in exs)
    acts = [h["action"] for h in c.get(f"/workflows/{wf_id}/history").json()]
    assert acts == ["created", "edited", "edited", "approved", "published"]
    blob = b"".join(p.read_bytes() for p in db.parent.iterdir() if p.name.startswith(db.name))
    for case in CASES:
        assert case["approval_pin"].encode() not in blob
    assert SECRET_PIN.encode() not in blob
