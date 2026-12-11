"""REST API: sessions, workflow review routes and error mapping."""
import pytest
from conftest import make_wf

URL = "http://127.0.0.1:1"


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient
    from wfcore.api import create_app
    with TestClient(create_app(str(tmp_path / "api.db"))) as c:
        yield c


EVENT = {"type": "click", "timestamp": 1.0, "url": "http://x/a.html", "value": None, "coords": None,
         "viewport": None, "screenshot": None,
         "target": {"tag": "button", "role": "button", "name": "Go", "label": None, "text": "Go",
                    "selector": "#go", "input_type": None, "attributes": {"id": "go"}}}


def test_session_lifecycle(client):
    r = client.post("/sessions", json={"name": "demo"})
    assert r.status_code == 200 and r.json()["state"] == "IDLE"
    sid = r.json()["session_id"]
    assert client.post(f"/sessions/{sid}/events", json=EVENT).status_code == 409
    assert client.post(f"/sessions/{sid}/start").json() == {"state": "RECORDING"}
    eid = client.post(f"/sessions/{sid}/events", json=EVENT).json()["event_id"]
    evs = client.get(f"/sessions/{sid}/events").json()
    assert [e["event_id"] for e in evs] == [eid]
    assert client.post(f"/sessions/{sid}/compile", json={"name": "x", "user": "u"}).status_code == 409
    assert client.post(f"/sessions/{sid}/pause").json() == {"state": "PAUSED"}
    assert client.post(f"/sessions/{sid}/resume").json() == {"state": "RECORDING"}
    assert client.post(f"/sessions/{sid}/stop").json() == {"state": "PROCESSING"}
    assert client.post(f"/sessions/{sid}/finalize").json() == {"state": "READY_FOR_REVIEW"}
    assert client.post(f"/sessions/{sid}/events", json=EVENT).status_code == 409
    assert client.post("/sessions/nope/start").status_code == 404


def test_compile_saves_draft(client):
    sid = client.post("/sessions", json={"name": "demo"}).json()["session_id"]
    client.post(f"/sessions/{sid}/start")
    client.post(f"/sessions/{sid}/events", json=EVENT)
    client.post(f"/sessions/{sid}/stop")
    client.post(f"/sessions/{sid}/finalize")
    out = client.post(f"/sessions/{sid}/compile", json={"name": "Demo", "user": "ana"}).json()
    assert set(out) >= {"workflow", "instructions", "warnings"}
    wf_id = out["workflow"]["workflow_id"]
    assert client.get(f"/workflows/{wf_id}").json() == out["workflow"]
    assert client.get(f"/workflows/{wf_id}/history").json()[0]["action"] == "created"


def test_review_routes_and_errors(client, tmp_path):
    from wfcore.repo import WorkflowRepo
    wf = make_wf(URL, [{"action": "click", "target": {"role": "button", "name": "Go"}},
                       {"action": "click", "target": {"text": "Other"}}])
    seed = WorkflowRepo(str(tmp_path / "api.db"))      # same file as the app
    seed.save_draft(wf, "ana")
    seed.close()
    w = client.patch("/workflows/wf_test/steps/step_002", json={"changes": {"name": "Press Go"}, "user": "ben"})
    assert w.status_code == 200 and w.json()["steps"][1]["name"] == "Press Go"
    bad = client.patch("/workflows/wf_test/steps/step_002", json={"changes": {"value": "{{nope}}"}, "user": "b"})
    assert bad.status_code == 422 and isinstance(bad.json()["detail"], str)
    assert client.patch("/workflows/wf_test/steps/step_002",
                        json={"changes": {"id": "step_009"}, "user": "b"}).status_code == 400
    assert client.patch("/workflows/wf_test/steps/step_404", json={"changes": {}, "user": "b"}).status_code == 404
    added = client.post("/workflows/wf_test/steps", json={"step": {"name": "W", "action": "wait",
                        "target": {"ms": 5}}, "after": "step_001", "user": "ben"}).json()
    assert [s["id"] for s in added["steps"]] == ["step_001", "step_004", "step_002", "step_003"]
    left = client.delete("/workflows/wf_test/steps/step_004", params={"user": "ben"}).json()
    assert len(left["steps"]) == 3
    assert client.post("/workflows/wf_test/publish", json={"user": "dan"}).status_code == 409
    assert client.post("/workflows/wf_test/executions", json={"inputs": {}, "user": "e"}).status_code == 409
    a = client.post("/workflows/wf_test/approve", json={"user": "carla"}).json()
    assert a["version"] == 1 and a["approved_by"] == "carla" and len(a["checksum"]) == 64
    assert client.post("/workflows/wf_test/approve", json={"user": "carla"}).status_code == 409
    assert client.post("/workflows/wf_test/publish", json={"user": "dan"}).json()["status"] == "published"
    v2 = client.patch("/workflows/wf_test/steps/step_002", json={"changes": {"name": "v2"}, "user": "ben"})
    assert v2.json()["version"] == 2
    assert client.get("/workflows/wf_test", params={"version": 1}).json()["status"] == "published"
    vs = client.get("/workflows/wf_test/versions").json()
    assert [(v["version"], v["status"]) for v in vs] == [(1, "published"), (2, "pending_review")]
    acts = [h["action"] for h in client.get("/workflows/wf_test/history").json()]
    assert acts == ["created", "edited", "edited", "edited", "approved", "published", "edited"]
    assert client.get("/workflows/nope").status_code == 404
    assert client.get("/workflows/wf_test/executions").json() == []
    assert client.get("/executions/nope").status_code == 404


def test_lazy_module_app(tmp_path, monkeypatch):
    import fastapi
    monkeypatch.setenv("WFCORE_DB", str(tmp_path / "env.db"))
    from wfcore.api import app
    assert isinstance(app, fastapi.FastAPI)
