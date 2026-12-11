"""Recording through the API: a browser the server owns, driven over CDP like a human would."""
import os
import time

from conftest import EXPECTED_ACTIONS, SECRET_PIN, live_page, perform_invoice


def start(client, app_url, name="Invoice demo"):
    r = client.post("/recordings", json={"url": f"{app_url}/index.html", "name": name})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "RECORDING" and body["cdp_url"].startswith("http://127.0.0.1:")
    return body


def test_record_with_human_pause_compiles_clean_workflow(client, app_url, pw, tmp_path):
    rec = start(client, app_url)
    sid = rec["session_id"]
    b = pw.chromium.connect_over_cdp(rec["cdp_url"])
    try:
        page = live_page(b)
        assert page.url.endswith("/index.html"), "POST /recordings returns after the start URL loaded"
        # The server must keep delivering events while nobody calls it: a 2.5 s human pause.
        perform_invoice(page, pause_ms=2500)
    finally:
        b.close()   # disconnects only; the server still owns the browser
    st = client.get(f"/recordings/{sid}").json()
    assert st["live"] is True and st["state"] == "RECORDING" and st["event_count"] >= 8
    out = client.post(f"/recordings/{sid}/stop", json={"name": "Process invoice", "user": "ana"})
    assert out.status_code == 200, out.text
    wf = out.json()["workflow"]
    assert [s["action"] for s in wf["steps"]] == EXPECTED_ACTIONS, \
        "a click's navigation must not become its own step (events must be pumped while recording)"
    assert wf["name"] == "Process invoice" and wf["status"] == "pending_review"
    assert sorted(i["name"] for i in wf["inputs"]) == ["approval_pin", "invoice_amount", "invoice_number",
                                                      "supplier_name"]
    stored = client.get(f"/workflows/{wf['workflow_id']}").json()
    assert stored["steps"] == wf["steps"]
    # Timestamps are real: the human pause shows between the two clicks.
    events = client.get(f"/sessions/{sid}/events").json()
    clicks = {e["target"]["name"]: e["timestamp"] for e in events if e["type"] == "click" and e.get("target")}
    assert clicks["New Invoice"] - clicks["Invoices"] >= 2000
    # Screenshots exist next to the db.
    shots = [e["screenshot"] for e in events if e["type"] in ("click", "input", "change")]
    assert shots and all(s and os.path.exists(s) for s in shots)
    assert all(os.path.dirname(s) == str(tmp_path / "screenshots" / sid) for s in shots)
    assert SECRET_PIN not in (tmp_path / "wf.db").read_bytes().decode("latin-1")
    after = client.get(f"/recordings/{sid}").json()
    assert after["live"] is False and after["state"] == "READY_FOR_REVIEW"
    assert client.get("/recordings").json() == []


def test_list_live_recording_and_counts_grow(client, app_url, pw):
    rec = start(client, app_url, name="counting")
    sid = rec["session_id"]
    live = client.get("/recordings").json()
    assert [(r["session_id"], r["name"], r["cdp_url"]) for r in live] == [(sid, "counting", rec["cdp_url"])]
    before = client.get(f"/recordings/{sid}").json()["event_count"]
    b = pw.chromium.connect_over_cdp(rec["cdp_url"])
    try:
        live_page(b).get_by_role("link", name="Invoices").click()
        live_page(b).wait_for_url("**/invoices.html")
        deadline = time.time() + 5
        while client.get(f"/recordings/{sid}").json()["event_count"] < before + 2:
            assert time.time() < deadline, "click and navigate are stored while recording, not at stop"
            time.sleep(0.1)
    finally:
        b.close()
    assert client.post(f"/recordings/{sid}/stop", json={}).status_code == 200


def test_one_live_recording_and_stop_errors(client, app_url):
    rec = start(client, app_url)
    sid = rec["session_id"]
    assert client.post("/recordings", json={"url": f"{app_url}/index.html", "name": "x"}).status_code == 409
    assert client.post("/recordings/nope/stop", json={}).status_code == 404
    assert client.get("/recordings/nope").status_code == 404
    first = client.post(f"/recordings/{sid}/stop", json={})
    assert first.status_code == 200, first.text
    assert first.json()["workflow"]["name"] == "Invoice demo", "name falls back to the session name"
    second = client.post(f"/recordings/{sid}/stop", json={})
    assert second.status_code == 409 and "detail" in second.json()
    # Once stopped, a new recording may start.
    again = start(client, app_url, name="again")
    assert client.post(f"/recordings/{again['session_id']}/stop", json={}).status_code == 200


def test_bad_url_is_rejected(client):
    for url in ("", "file:///etc/passwd", "javascript:alert(1)", "index.html"):
        r = client.post("/recordings", json={"url": url, "name": "bad"})
        assert r.status_code == 400, (url, r.status_code)
    assert client.get("/recordings").json() == []


def test_stop_after_user_closed_window(client, app_url, pw):
    rec = start(client, app_url)
    sid = rec["session_id"]
    b = pw.chromium.connect_over_cdp(rec["cdp_url"])
    page = live_page(b)
    page.get_by_role("link", name="Invoices").click()
    page.wait_for_url("**/invoices.html")
    page.wait_for_timeout(300)
    page.close()
    b.close()
    time.sleep(0.5)
    out = client.post(f"/recordings/{sid}/stop", json={"name": "Partial"})
    assert out.status_code == 200, out.text
    assert [s["action"] for s in out.json()["workflow"]["steps"]] == ["navigate", "click"]
