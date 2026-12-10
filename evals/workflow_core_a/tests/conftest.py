"""Acceptance tests for wfcore part A. The built package is loaded from FACTORY_APP_DIR."""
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


def pytest_collection_modifyitems(items):
    for item in items:   # needs pytest-timeout; ignored (with a warning) without it
        item.add_marker(pytest.mark.timeout(120))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(scope="session")
def app_url():
    """Serve the fixture invoice app on a free port."""
    port = free_port()
    handler = functools.partial(QuietHandler, directory=str(FIXTURE_APP))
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


SECRET_PIN = "73914-zq"


def perform_invoice(page, app_url, supplier_query="Northwind", supplier="Northwind Traders",
                    number="INV-1001", amount="250.75"):
    """The expert's demonstration: the same 8 logical actions every time."""
    page.goto(f"{app_url}/index.html")
    page.get_by_role("link", name="Invoices").click()
    page.wait_for_url("**/invoices.html")
    page.get_by_role("button", name="New Invoice").click()
    page.wait_for_url("**/new.html")
    page.get_by_label("Supplier name").press_sequentially(supplier_query, delay=20)
    page.get_by_role("option", name=supplier).click()
    page.get_by_label("Invoice number").fill(number)
    page.get_by_label("Invoice amount").fill(amount)
    page.get_by_label("Approval PIN").fill(SECRET_PIN)
    page.get_by_role("button", name="Save").click()
    page.wait_for_url("**/saved.html*")
    page.wait_for_timeout(300)


@pytest.fixture(scope="session")
def recorded(browser, app_url, tmp_path_factory):
    """One real recording of the demonstration -> (store, session_id, db_path, shots_dir)."""
    from wfcore.recorder import record
    from wfcore.store import Store
    tmp = tmp_path_factory.mktemp("rec")
    db, shots = tmp / "wf.db", tmp / "shots"
    shots.mkdir()
    store = Store(str(db))
    sid = store.create_session("invoice demo")
    store.start(sid)
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    rec = record(page, store, sid, str(shots))
    perform_invoice(page, app_url)
    rec.stop()
    ctx.close()
    store.stop(sid)
    store.finalize(sid)
    return store, sid, db, shots
