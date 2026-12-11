"""The studio page, driven in a browser like a person would use it."""
import re
from urllib.parse import parse_qs, urlparse

import httpx
from conftest import INVOICES, REQUESTS, hand_workflow, live_page, perform_invoice
from playwright.sync_api import expect

LONG = 60_000


def seed(db, wf):
    from wfcore.repo import WorkflowRepo
    r = WorkflowRepo(db)
    try:
        return r.save_draft(wf, "seed")
    finally:
        r.close()


def open_wf(page, base, wf_id):
    page.goto(f"{base}/#/workflows/{wf_id}")
    expect(page.get_by_test_id("wf-status")).not_to_be_empty()


def test_studio_is_html(studio):
    base, _ = studio
    r = httpx.get(f"{base}/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "<script" in r.text
    assert not re.search(r"<(script|link)[^>]+(src|href)=[\"']?(https?:)?//", r.text), "no external scripts or styles"


def test_home_lists_workflows(studio, page, app_url):
    base, db = studio
    seed(db, hand_workflow(app_url, wf_id="wf_one", name="First flow"))
    seed(db, hand_workflow(app_url, wf_id="wf_two", name="Second flow", target={"coords": {"x": 0.1, "y": 0.1}}))
    api = httpx.get(f"{base}/workflows").json()
    assert [(w["workflow_id"], w["name"], w["version"], w["status"]) for w in api] == [
        ("wf_one", "First flow", 1, "pending_review"), ("wf_two", "Second flow", 1, "needs_correction")]
    page.goto(f"{base}/")
    table = page.get_by_role("table", name="Workflows")
    expect(table.get_by_role("link", name="Second flow")).to_be_visible()
    expect(table.get_by_role("row").filter(has_text="Second flow")).to_contain_text("needs_correction")
    table.get_by_role("link", name="First flow").click()
    expect(page).to_have_url(re.compile(r"#/workflows/wf_one$"))
    expect(page.get_by_role("heading", level=1)).to_have_text("First flow")
    expect(page.get_by_test_id("wf-status")).to_have_text("pending_review")
    expect(page.get_by_test_id("wf-version")).to_have_text("1")
    steps = page.locator("ol > li[data-testid^='step-']")
    expect(steps).to_have_count(2)
    expect(page.get_by_test_id("step-step_002")).to_contain_text("Click Invoices")
    page.get_by_role("link", name="All workflows").click()
    expect(page.get_by_role("table", name="Workflows")).to_be_visible()


def test_edit_step_and_bad_json(studio, page, app_url):
    base, db = studio
    wf_id = seed(db, hand_workflow(app_url, wf_id="wf_edit", name="Editable"))
    open_wf(page, base, wf_id)
    li = page.get_by_test_id("step-step_002")
    li.get_by_role("button", name="Edit step_002").click()
    expect(li.get_by_label("Step name")).to_have_value("Click Invoices")
    expect(li.get_by_label("Step value")).to_have_count(0)   # a click has no value
    # Broken JSON: an alert, nothing sent.
    li.get_by_label("Target JSON").fill("{not json")
    li.get_by_role("button", name="Save step").click()
    expect(page.get_by_role("alert")).to_be_visible()
    assert httpx.get(f"{base}/workflows/{wf_id}").json()["steps"][1]["target"] == {"role": "link", "name": "Invoices"}
    assert [h["action"] for h in httpx.get(f"{base}/workflows/{wf_id}/history").json()] == ["created"]
    # A real edit.
    li.get_by_label("Step name").fill("Open the invoice list")
    li.get_by_label("Target JSON").fill('{"label": "Invoices", "selector": "nav a"}')
    li.get_by_role("button", name="Save step").click()
    expect(page.get_by_test_id("step-step_002")).to_contain_text("Open the invoice list")
    step = httpx.get(f"{base}/workflows/{wf_id}").json()["steps"][1]
    assert step["name"] == "Open the invoice list"
    assert step["target"] == {"label": "Invoices", "selector": "nav a"}
    hist = httpx.get(f"{base}/workflows/{wf_id}/history").json()
    assert [h["action"] for h in hist] == ["created", "edited"] and hist[1]["user"] == "studio"
    expect(page.get_by_test_id("history").locator("li")).to_have_count(2)


def test_delete_step_after_confirm(studio, page, app_url):
    base, db = studio
    wf = hand_workflow(app_url, wf_id="wf_del", name="Deletable")
    wf["steps"].append({"id": "step_003", "name": "Wait a bit", "action": "wait", "target": {"ms": 10}})
    wf_id = seed(db, wf)
    open_wf(page, base, wf_id)
    page.once("dialog", lambda d: d.dismiss())
    page.get_by_role("button", name="Delete step_003").click()
    page.wait_for_timeout(500)
    assert len(httpx.get(f"{base}/workflows/{wf_id}").json()["steps"]) == 3, "dismissed confirm deletes nothing"
    page.once("dialog", lambda d: d.accept())
    page.get_by_role("button", name="Delete step_003").click()
    expect(page.get_by_test_id("step-step_003")).to_have_count(0)
    assert [s["id"] for s in httpx.get(f"{base}/workflows/{wf_id}").json()["steps"]] == ["step_001", "step_002"]


def test_approve_refused_shows_alert(studio, page, app_url):
    base, db = studio
    wf_id = seed(db, hand_workflow(app_url, wf_id="wf_bad", name="Broken",
                                   target={"coords": {"x": 0.1, "y": 0.1}}))
    open_wf(page, base, wf_id)
    expect(page.get_by_test_id("wf-status")).to_have_text("needs_correction")
    expect(page.get_by_role("button", name="Run")).to_have_count(0)   # nothing published yet
    page.get_by_role("button", name="Approve").click()
    expect(page.get_by_role("alert")).not_to_be_empty()
    expect(page.get_by_test_id("wf-status")).to_have_text("needs_correction")


def test_full_flow_in_studio(studio, page, pw, app_url):
    base, _ = studio
    page.goto(f"{base}/")
    page.get_by_label("Start URL").fill(f"{app_url}/index.html")
    page.get_by_label("Workflow name").fill("Process invoice")
    page.get_by_role("button", name="Start recording").click()
    expect(page.get_by_test_id("recording-status")).to_contain_text("Recording", timeout=LONG)
    live = httpx.get(f"{base}/recordings").json()
    assert len(live) == 1 and live[0]["name"] == "Process invoice"
    b = pw.chromium.connect_over_cdp(live[0]["cdp_url"])
    try:
        perform_invoice(live_page(b), pause_ms=1500)
    finally:
        b.close()
    # The status refreshes while recording.
    expect(page.get_by_test_id("recording-status")).to_contain_text(re.compile(r"\d\d"), timeout=10_000)
    page.get_by_role("button", name="Stop and compile").click()
    expect(page).to_have_url(re.compile(r"#/workflows/[^/]+$"), timeout=LONG)
    wf_id = page.url.rsplit("/", 1)[1]
    expect(page.get_by_role("heading", level=1)).to_have_text("Process invoice")
    expect(page.get_by_test_id("wf-status")).to_have_text("pending_review")
    expect(page.locator("ol > li[data-testid^='step-']")).to_have_count(8)
    expect(page.get_by_test_id("warnings")).to_be_attached()

    # Review: rename the Save step and pin its target.
    wf = httpx.get(f"{base}/workflows/{wf_id}").json()
    save_id = [s["id"] for s in wf["steps"] if s["action"] == "click" and s["target"].get("name") == "Save"][0]
    li = page.get_by_test_id(f"step-{save_id}")
    li.get_by_role("button", name=f"Edit {save_id}").click()
    li.get_by_label("Step name").fill("Save the invoice")
    li.get_by_label("Target JSON").fill('{"role": "button", "name": "Save"}')
    li.get_by_role("button", name="Save step").click()
    expect(page.get_by_test_id(f"step-{save_id}")).to_contain_text("Save the invoice")

    page.get_by_role("button", name="Approve").click()
    expect(page.get_by_test_id("wf-status")).to_have_text("approved")
    page.get_by_role("button", name="Publish").click()
    expect(page.get_by_test_id("wf-status")).to_have_text("published")
    hist = page.get_by_test_id("history")
    expect(hist).to_contain_text("approved")
    expect(hist).to_contain_text("published")

    # Run with a supplier that never existed before: any name works.
    expect(page.get_by_label("approval_pin", exact=True)).to_have_attribute("type", "password")
    page.get_by_label("supplier_name", exact=True).fill("Zephyr Brand-New Co")
    page.get_by_label("invoice_number", exact=True).fill("INV-5150")
    page.get_by_label("invoice_amount", exact=True).fill("77.5")
    page.get_by_label("approval_pin", exact=True).fill("1234-run")
    REQUESTS.clear()
    page.get_by_role("button", name="Run").click()
    expect(page.get_by_test_id("run-status")).to_have_text("completed", timeout=LONG)
    expect(page.get_by_test_id("run-steps").locator("li")).to_have_count(8)
    assert INVOICES[-1] == {"supplier": "Zephyr Brand-New Co", "number": "INV-5150", "amount": "77.5",
                            "pin_len": 8}
    saved = [parse_qs(urlparse(p).query) for p in REQUESTS if p.startswith("/saved.html")]
    assert saved and saved[-1]["supplier"] == ["Zephyr Brand-New Co"]

    # And again with a second supplier.
    page.get_by_label("supplier_name", exact=True).fill("a")
    page.get_by_label("invoice_number", exact=True).fill("INV-5151")
    page.get_by_role("button", name="Run").click()
    expect(page.get_by_test_id("run-status")).to_have_text("completed", timeout=LONG)
    assert INVOICES[-1]["supplier"] == "a" and INVOICES[-1]["number"] == "INV-5151"
    expect(page.get_by_test_id("executions").locator("li")).to_have_count(2)

    # A missing input: the API's 422 detail shows as an alert.
    page.get_by_label("invoice_number", exact=True).fill("")
    page.get_by_role("button", name="Run").click()
    expect(page.get_by_role("alert")).to_contain_text("invoice_number")
    assert "1234-run" not in page.get_by_test_id("run-steps").inner_text()


def test_status_shows_recording_started_elsewhere(studio, page, app_url):
    base, _ = studio
    r = httpx.post(f"{base}/recordings", json={"url": f"{app_url}/index.html", "name": "From API"}, timeout=60)
    assert r.status_code == 200, r.text
    try:
        page.goto(f"{base}/")
        expect(page.get_by_test_id("recording-status")).to_contain_text("Recording", timeout=10_000)
        page.get_by_role("button", name="Stop and compile").click()
        expect(page).to_have_url(re.compile(r"#/workflows/[^/]+$"), timeout=LONG)
        expect(page.get_by_role("heading", level=1)).to_have_text("From API")
    finally:
        httpx.post(f"{base}/recordings/{r.json()['session_id']}/stop", json={}, timeout=60)


def test_failed_run_shows_step_error(studio, page, app_url):
    from wfcore.repo import WorkflowRepo
    base, db = studio
    r = WorkflowRepo(db)
    try:
        wf_id = r.save_draft(hand_workflow(app_url, wf_id="wf_fail", name="Fails",
                                           target={"role": "button", "name": "Archive everything"}), "seed")
        r.approve(wf_id, "seed")
        r.publish(wf_id, "seed")
    finally:
        r.close()
    open_wf(page, base, wf_id)
    page.get_by_role("button", name="Run").click()
    expect(page.get_by_test_id("run-status")).to_have_text("failed", timeout=LONG)
    expect(page.get_by_test_id("run-steps")).to_contain_text("Archive everything")
    expect(page.get_by_test_id("run-steps")).to_contain_text("TargetNotFoundError")
