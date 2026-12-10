"""AC-01, AC-03, AC-04, AC-05 on a real Chromium recording of the fixture app."""
from pathlib import Path

from conftest import SECRET_PIN, perform_invoice


def test_navigation_recorded_in_order(recorded):
    store, sid, _, _ = recorded
    navs = [e["url"] for e in store.events(sid) if e["type"] == "navigate"]
    pages = [u.split("/")[-1].split("?")[0] for u in navs]
    assert pages == ["index.html", "invoices.html", "new.html", "saved.html"]


def test_timestamps_monotonic(recorded):
    store, sid, _, _ = recorded
    ts = [e["timestamp"] for e in store.events(sid)]
    assert ts == sorted(ts)


def test_interactions_have_screenshots_and_coords(recorded):
    store, sid, _, _ = recorded
    acts = [e for e in store.events(sid) if e["type"] in ("click", "input", "change")]
    clicks = [e for e in acts if e["type"] == "click"]
    assert len(clicks) >= 4
    for e in acts:
        assert e["screenshot"] and Path(e["screenshot"]).is_file()
        assert Path(e["screenshot"]).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    for e in clicks:
        c = e["coords"]
        assert c["system"] == "normalized" and 0 <= c["x"] <= 1 and 0 <= c["y"] <= 1
        assert c["reference_width"] == 1280 and c["reference_height"] == 800


def test_targets_identified_by_role(recorded):
    from wfcore.observe import identify
    store, sid, _, _ = recorded
    acts = [e for e in store.events(sid) if e["type"] in ("click", "input", "change")]
    by_role = [e for e in acts if identify(e["target"])[0] == "role"]
    assert len(by_role) / len(acts) >= 0.95
    names = {(e["target"]["role"], e["target"]["name"]) for e in acts}
    for want in [("link", "Invoices"), ("button", "New Invoice"), ("option", "Northwind Traders"),
                 ("textbox", "Supplier name"), ("button", "Save")]:
        assert want in names, want


def test_password_masked_in_recording(recorded):
    store, sid, db, _ = recorded
    pins = [e for e in store.events(sid) if e["type"] == "input"
            and e["target"]["input_type"] == "password"]
    assert pins and all(isinstance(e["value"], dict) and e["value"]["masked"] for e in pins)
    for f in Path(db).parent.iterdir():
        if f.is_file():
            assert SECRET_PIN.encode() not in f.read_bytes(), f.name


def test_paused_events_dropped(browser, app_url, tmp_path):
    from wfcore.recorder import record
    from wfcore.store import Store
    store = Store(str(tmp_path / "p.db"))
    sid = store.create_session()
    store.start(sid)
    ctx = browser.new_context()
    page = ctx.new_page()
    rec = record(page, store, sid, str(tmp_path))
    page.goto(f"{app_url}/index.html")
    page.wait_for_timeout(200)
    store.pause(sid)
    page.get_by_role("link", name="Invoices").click()
    page.wait_for_url("**/invoices.html")
    page.wait_for_timeout(200)
    rec.stop()
    ctx.close()
    assert [e["type"] for e in store.events(sid)] == ["navigate"]


def test_identify_priority():
    from wfcore.observe import identify
    base = {"tag": "button", "role": None, "name": None, "label": None, "text": None,
            "selector": None, "input_type": None, "attributes": {}}
    assert identify({**base, "role": "button", "name": "Go"}) == ("role", 0.95)
    assert identify({**base, "attributes": {"data-testid": "go"}}) == ("attribute", 0.9)
    assert identify({**base, "attributes": {"id": "btn-48213"}, "text": "Go"}) == ("text", 0.8)
    assert identify({**base, "selector": "div > span"}) == ("selector", 0.6)
    assert identify(base)[0] is None
    assert perform_invoice   # imported helper exists for other tests
