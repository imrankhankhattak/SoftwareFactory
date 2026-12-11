"""Acceptance tests for wfcore part B. The built package is loaded from FACTORY_APP_DIR."""
import functools
import http.server
import os
import socket
import sys
import threading
from pathlib import Path

import pytest

APP_DIR = os.environ.get("FACTORY_APP_DIR", "")
if APP_DIR:
    sys.path.insert(0, APP_DIR)
FIXTURE_APP = Path(__file__).parent / "fixtures" / "invoice_app"
REQUESTS: list[str] = []   # every path the fixture server was asked for


def pytest_collection_modifyitems(items):
    for item in items:   # needs pytest-timeout
        item.add_marker(pytest.mark.timeout(180))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RecordingHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        REQUESTS.append(self.path)
        super().do_GET()


@pytest.fixture(scope="session")
def app_url():
    port = free_port()
    handler = functools.partial(RecordingHandler, directory=str(FIXTURE_APP))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True)
        yield b
        b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    pg = ctx.new_page()
    yield pg
    ctx.close()


@pytest.fixture
def repo(tmp_path):
    from wfcore.repo import WorkflowRepo
    r = WorkflowRepo(str(tmp_path / "wf.db"))
    yield r
    r.close()


SECRET_PIN = "73914-zq"


def perform_invoice(page, app_url, supplier="Northwind Traders", number="INV-1001", amount="250.75"):
    """The expert's demonstration. The full supplier name is typed, so the option is parameterised."""
    page.goto(f"{app_url}/index.html")
    page.get_by_role("link", name="Invoices").click()
    page.wait_for_url("**/invoices.html")
    page.get_by_role("button", name="New Invoice").click()
    page.wait_for_url("**/new.html")
    page.get_by_label("Supplier name").press_sequentially(supplier, delay=20)
    page.get_by_role("option", name=supplier).click()
    page.get_by_label("Invoice number").fill(number)
    page.get_by_label("Invoice amount").fill(amount)
    page.get_by_label("Approval PIN").fill(SECRET_PIN)
    page.get_by_role("button", name="Save").click()
    page.wait_for_url("**/saved.html*")
    page.wait_for_timeout(300)


@pytest.fixture(scope="session")
def recorded(browser, app_url, tmp_path_factory):
    """One real recording, in its own db -> (db_path, session_id). The session is READY_FOR_REVIEW."""
    from wfcore.recorder import record
    from wfcore.store import Store
    tmp = tmp_path_factory.mktemp("rec")
    db, shots = tmp / "wf.db", tmp / "shots"
    shots.mkdir()
    store = Store(str(db))
    sid = store.create_session("invoice demo")
    store.start(sid)
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    pg = ctx.new_page()
    rec = record(pg, store, sid, str(shots))
    perform_invoice(pg, app_url)
    rec.stop()
    ctx.close()
    store.stop(sid)
    store.finalize(sid)
    store.close()
    return db, sid


def make_wf(app_url, steps, inputs=(), wf_id="wf_test", timeout=3):
    """A hand-written workflow that starts on exec.html."""
    nav = {"id": "step_001", "name": "Open checks page", "action": "navigate",
           "target": {"url": f"{app_url}/exec.html"}, "expected_result": {"url_contains": "exec.html"}}
    out = [nav]
    for i, s in enumerate(steps, start=2):
        out.append({"id": f"step_{i:03d}", "name": s.get("name", f"Step {i}"), **s})
    return {"workflow_id": wf_id, "name": "Checks", "version": 1, "status": "pending_review",
            "inputs": [dict(i) for i in inputs],
            "execution_settings": {"browser": "chromium", "timeout_seconds": timeout, "max_retries": 0,
                                   "require_step_validation": True},
            "steps": out}


def publish(repo, wf, user="ana"):
    wf_id = repo.save_draft(wf, user)
    repo.approve(wf_id, user)
    repo.publish(wf_id, user)
    return wf_id


def clicks(page) -> list[str]:
    return [c for c in page.locator("#log").get_attribute("data-clicks").split(";") if c]
