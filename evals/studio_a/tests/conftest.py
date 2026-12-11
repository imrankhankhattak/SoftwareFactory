"""Acceptance tests for wfcore studio part A. The built package is loaded from FACTORY_APP_DIR."""
import os
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

APP_DIR = os.environ.get("FACTORY_APP_DIR", "")
if APP_DIR:
    sys.path.insert(0, APP_DIR)
sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
from invoice_server import INVOICES, REQUESTS, make_server  # noqa: E402,F401  (stored invoices, GET paths)

SECRET_PIN = "73914-zq"


def pytest_collection_modifyitems(items):
    for item in items:   # needs pytest-timeout
        item.add_marker(pytest.mark.timeout(960 if "regression" in item.nodeid else 240))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def app_url():
    port = free_port()
    server = make_server(port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


@pytest.fixture(scope="session")
def pw():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        yield p


@pytest.fixture(scope="session")
def browser(pw):
    b = pw.chromium.launch(headless=True)
    yield b
    b.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    pg = ctx.new_page()
    yield pg
    ctx.close()


@pytest.fixture
def client(tmp_path):
    """TestClient on a fresh db, recording browsers headless."""
    from fastapi.testclient import TestClient
    from wfcore.api import create_app
    with TestClient(create_app(str(tmp_path / "wf.db"), headless=True)) as c:
        yield c


@pytest.fixture
def studio(tmp_path):
    """The real app on uvicorn in a thread -> (base_url, db_path)."""
    import uvicorn
    from wfcore.api import create_app
    db = str(tmp_path / "studio.db")
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(db, headless=True), host="127.0.0.1", port=port,
                                           log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.time() + 20
    while not server.started:
        assert time.time() < deadline, "uvicorn did not start"
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", db
    server.should_exit = True
    t.join(20)


def live_page(cdp_browser):
    """The single page of the recording browser, as seen over CDP."""
    pages = [p for c in cdp_browser.contexts for p in c.pages]
    assert len(pages) == 1, f"recording browser should have one page, has {len(pages)}"
    return pages[0]


def perform_invoice(page, supplier="Northwind Traders", number="INV-1001", amount="250.75", pause_ms=0):
    """The expert's demonstration, starting on index.html. pause_ms is a human pause after the first click."""
    page.get_by_role("link", name="Invoices").click()
    page.wait_for_url("**/invoices.html")
    if pause_ms:
        page.wait_for_timeout(pause_ms)
    page.get_by_role("button", name="New Invoice").click()
    page.wait_for_url("**/new.html")
    page.get_by_label("Supplier name").press_sequentially(supplier, delay=20)
    page.get_by_label("Invoice number").fill(number)
    page.get_by_label("Invoice amount").fill(amount)
    page.get_by_label("Approval PIN").fill(SECRET_PIN)
    page.get_by_role("button", name="Save").click()
    page.wait_for_url("**/saved.html*")
    page.wait_for_timeout(300)


EXPECTED_ACTIONS = ["navigate", "click", "click", "input", "input", "input", "input", "click"]


def hand_workflow(app_url, wf_id="wf_hand", name="Hand workflow", target=None):
    """A valid two-step workflow, written by hand."""
    return {"workflow_id": wf_id, "name": name, "version": 1, "status": "pending_review",
            "inputs": [],
            "execution_settings": {"browser": "chromium", "timeout_seconds": 3, "max_retries": 0,
                                   "require_step_validation": True},
            "steps": [
                {"id": "step_001", "name": "Open home", "action": "navigate",
                 "target": {"url": f"{app_url}/index.html"}, "expected_result": {"url_contains": "index.html"}},
                {"id": "step_002", "name": "Click Invoices", "action": "click",
                 "target": target or {"role": "link", "name": "Invoices"},
                 "expected_result": {"url_contains": "invoices.html"}},
            ]}
