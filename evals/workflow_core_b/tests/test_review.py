"""Review, versioning, approval and publishing (AC-08, AC-09, AC-12)."""
import copy
import hashlib
import json
from datetime import datetime

import pytest
from conftest import make_wf

URL = "http://127.0.0.1:1"
GO = {"action": "click", "target": {"role": "button", "name": "Go"}}
COMMENT = {"action": "input", "target": {"label": "Comment"}, "value": "{{comment}}"}
INPUTS = [{"name": "comment", "type": "string", "required": True}]


def wf(**kw):
    return make_wf(URL, [GO, COMMENT], INPUTS, **kw)


def checksum(w):
    body = {k: v for k, v in w.items() if k != "status"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def test_save_and_get(repo):
    wf_id = repo.save_draft(wf(), "ana")
    assert wf_id == "wf_test"
    got = repo.get(wf_id)
    assert got["version"] == 1 and got["status"] == "pending_review"
    assert [s["id"] for s in got["steps"]] == ["step_001", "step_002", "step_003"]
    got["name"] = "mutated"
    assert repo.get(wf_id)["name"] == "Checks", "get() must return a copy"
    with pytest.raises(ValueError):
        repo.save_draft(wf(), "ana")


def test_invalid_draft_rejected(repo):
    from wfcore.errors import ValidationError
    bad = wf()
    bad["steps"][2]["value"] = "{{undeclared}}"
    with pytest.raises(ValidationError) as ei:
        repo.save_draft(bad, "ana")
    assert ei.value.errors
    with pytest.raises(KeyError):
        repo.get("wf_test")


def test_unknown_ids(repo):
    with pytest.raises(KeyError):
        repo.get("nope")
    with pytest.raises(KeyError):
        repo.approve("nope", "ana")
    repo.save_draft(wf(), "ana")
    with pytest.raises(KeyError):
        repo.edit_step("wf_test", "step_999", {"name": "x"}, "ana")


def test_status_recomputed_and_fix_target(repo):
    from wfcore.errors import InvalidStateError
    w = wf()
    w["steps"][1]["target"] = {"coords": {"x": 0.5, "y": 0.5, "system": "normalized"}}
    wf_id = repo.save_draft(w, "ana")
    assert repo.get(wf_id)["status"] == "needs_correction"
    with pytest.raises(InvalidStateError):
        repo.approve(wf_id, "ana")
    fixed = repo.edit_step(wf_id, "step_002", {"target": {"role": "button", "name": "Go"}}, "ana")
    assert fixed["status"] == "pending_review" and fixed["version"] == 1
    assert fixed["steps"][1]["target"] == {"role": "button", "name": "Go"}, "target is replaced whole"


def test_edit_in_place_and_validation(repo):
    from wfcore.errors import ValidationError
    wf_id = repo.save_draft(wf(), "ana")
    out = repo.edit_step(wf_id, "step_002", {"name": "Press Go", "timeout_seconds": 5}, "ben")
    assert out["version"] == 1 and out["steps"][1]["name"] == "Press Go"
    before = repo.get(wf_id)
    with pytest.raises(ValidationError):
        repo.edit_step(wf_id, "step_003", {"value": "{{nope}}"}, "ben")
    with pytest.raises(ValidationError):
        repo.edit_step(wf_id, "step_002", {"action": "teleport"}, "ben")
    with pytest.raises(ValueError):
        repo.edit_step(wf_id, "step_002", {"id": "step_050"}, "ben")
    assert repo.get(wf_id) == before


def test_add_delete_reorder(repo):
    wf_id = repo.save_draft(wf(), "ana")
    out = repo.add_step(wf_id, {"id": "x", "name": "Wait", "action": "wait", "target": {"ms": 10}}, "ana",
                        after="step_001")
    assert [s["id"] for s in out["steps"]] == ["step_001", "step_004", "step_002", "step_003"]
    out = repo.delete_step(wf_id, "step_002", "ana")
    assert [s["id"] for s in out["steps"]] == ["step_001", "step_004", "step_003"]
    out = repo.add_step(wf_id, {"name": "Go again", **GO}, "ana")
    assert out["steps"][-1]["id"] == "step_005"
    out = repo.reorder(wf_id, ["step_001", "step_003", "step_005", "step_004"], "ana")
    assert [s["id"] for s in out["steps"]] == ["step_001", "step_003", "step_005", "step_004"]
    with pytest.raises(ValueError):
        repo.reorder(wf_id, ["step_001", "step_003"], "ana")
    with pytest.raises(ValueError):
        repo.reorder(wf_id, ["step_001", "step_003", "step_005", "step_999"], "ana")


def test_approve_record_and_checksum(repo):
    from wfcore.errors import InvalidStateError
    wf_id = repo.save_draft(wf(), "ana")
    a = repo.approve(wf_id, "carla")
    stored = repo.get(wf_id)
    assert stored["status"] == "approved"
    assert a["version"] == 1 and a["approved_by"] == "carla"
    assert a["checksum"] == checksum(stored)
    assert datetime.fromisoformat(a["approved_at"]).tzinfo is not None
    v = repo.versions(wf_id)
    assert v == [{"version": 1, "status": "approved", "checksum": a["checksum"],
                  "approved_by": "carla", "approved_at": a["approved_at"]}]
    with pytest.raises(InvalidStateError):
        repo.approve(wf_id, "carla")
    assert repo.verify(wf_id, 1) is True


def test_edit_after_approval_creates_new_version(repo):
    wf_id = repo.save_draft(wf(), "ana")
    a = repo.approve(wf_id, "carla")
    v1 = repo.get(wf_id, version=1)
    out = repo.edit_step(wf_id, "step_002", {"name": "Changed"}, "ben")
    assert out["version"] == 2 and out["status"] == "pending_review"
    assert repo.get(wf_id)["version"] == 2
    assert repo.get(wf_id, version=1) == v1, "an approved version is never modified"
    assert repo.verify(wf_id, 1) is True
    vs = repo.versions(wf_id)
    assert [(x["version"], x["status"]) for x in vs] == [(1, "approved"), (2, "pending_review")]
    assert vs[0]["checksum"] == a["checksum"] and vs[1]["checksum"] is None


def test_publish_and_archive(repo):
    from wfcore.errors import InvalidStateError, NotExecutableError
    wf_id = repo.save_draft(wf(), "ana")
    with pytest.raises(InvalidStateError):
        repo.publish(wf_id, "dan")
    with pytest.raises(NotExecutableError):
        repo.published(wf_id)
    repo.approve(wf_id, "carla")
    repo.publish(wf_id, "dan")
    assert repo.published(wf_id)["version"] == 1
    repo.edit_step(wf_id, "step_002", {"name": "Changed"}, "ben")
    with pytest.raises(InvalidStateError):
        repo.publish(wf_id, "dan")      # v2 is not approved yet
    assert repo.published(wf_id)["version"] == 1
    repo.approve(wf_id, "carla")
    repo.publish(wf_id, "dan")
    statuses = [(x["version"], x["status"]) for x in repo.versions(wf_id)]
    assert statuses == [(1, "archived"), (2, "published")]
    assert repo.published(wf_id)["steps"][1]["name"] == "Changed"
    assert repo.verify(wf_id, 1) and repo.verify(wf_id, 2)


def test_history(repo):
    wf_id = repo.save_draft(wf(), "ana")
    repo.edit_step(wf_id, "step_002", {"name": "x"}, "ben")
    repo.approve(wf_id, "carla")
    repo.publish(wf_id, "dan")
    repo.edit_step(wf_id, "step_002", {"name": "y"}, "ben")
    repo.approve(wf_id, "carla")
    repo.publish(wf_id, "dan")
    h = repo.history(wf_id)
    got = [(e["action"], e["user"], e["version"]) for e in h]
    assert got[:5] == [("created", "ana", 1), ("edited", "ben", 1), ("approved", "carla", 1),
                       ("published", "dan", 1), ("edited", "ben", 2)]
    assert ("archived", "dan", 1) in got and got[-1][0] == "published"
    assert all(set(e) >= {"at", "user", "action", "version", "detail"} for e in h)


def test_persists_across_reopen(tmp_path):
    from wfcore.repo import WorkflowRepo
    db = str(tmp_path / "p.db")
    r = WorkflowRepo(db)
    wf_id = r.save_draft(wf(), "ana")
    a = r.approve(wf_id, "carla")
    r.publish(wf_id, "dan")
    r.close()
    r2 = WorkflowRepo(db)
    assert r2.published(wf_id)["status"] == "published"
    assert r2.versions(wf_id)[0]["checksum"] == a["checksum"]
    assert len(r2.history(wf_id)) == 3
    r2.close()


def test_shares_db_with_store(tmp_path):
    from wfcore.repo import WorkflowRepo
    from wfcore.store import Store
    db = str(tmp_path / "shared.db")
    s = Store(db)
    sid = s.create_session("x")
    r = WorkflowRepo(db)
    r.save_draft(wf(), "ana")
    s.start(sid)
    assert s.state(sid) == "RECORDING" and r.get("wf_test")["version"] == 1
    s.close()
    r.close()


def test_compiled_recording_roundtrip(recorded, tmp_path):
    from wfcore.compiler import compile as wf_compile
    from wfcore.repo import WorkflowRepo
    from wfcore.store import Store
    db, sid = recorded
    s = Store(str(db))
    out = wf_compile(s.events(sid), name="Invoice")
    s.close()
    r = WorkflowRepo(str(tmp_path / "c.db"))
    wf_id = r.save_draft(copy.deepcopy(out["workflow"]), "ana")
    assert r.get(wf_id)["status"] == "pending_review"
    assert r.approve(wf_id, "carla")["checksum"] == checksum(r.get(wf_id))
    r.close()
