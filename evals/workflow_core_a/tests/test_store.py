"""AC-02 order, AC-13 privacy, AC-14 recovery, and the recording state machine."""
import os
import signal
import subprocess
import sys
import textwrap

import pytest


@pytest.fixture
def store(tmp_path):
    from wfcore.store import Store
    s = Store(str(tmp_path / "wf.db"))
    yield s
    s.close()


def ev(i, **kw):
    e = {"type": "click", "timestamp": 1_700_000_000_000 + i, "url": "http://x/a", "value": None,
         "coords": None, "viewport": None, "screenshot": None,
         "target": {"tag": "button", "role": "button", "name": f"b{i}", "label": None,
                    "text": f"b{i}", "selector": f"#b{i}", "input_type": None, "attributes": {}}}
    e.update(kw)
    return e


def test_coords_normalize():
    from wfcore.coords import denormalize, normalize
    c = normalize(1800, 900, 1920, 1080)
    assert c == {"x": 0.9375, "y": 0.8333, "system": "normalized",
                 "reference_width": 1920, "reference_height": 1080}
    assert denormalize(c, 1920, 1080) == (1800, 900)


def test_state_machine(store):
    from wfcore.errors import ImmutableError, InvalidStateError
    sid = store.create_session("s")
    assert store.state(sid) == "IDLE"
    with pytest.raises(InvalidStateError):
        store.add_event(sid, ev(1))
    store.start(sid)
    assert store.state(sid) == "RECORDING"
    store.pause(sid)
    with pytest.raises(InvalidStateError):
        store.add_event(sid, ev(1))
    with pytest.raises(InvalidStateError):
        store.start(sid)
    store.resume(sid)
    store.add_event(sid, ev(1))
    store.stop(sid)
    assert store.state(sid) == "PROCESSING"
    store.finalize(sid)
    assert store.state(sid) == "READY_FOR_REVIEW"
    with pytest.raises(ImmutableError):
        store.add_event(sid, ev(2))
    with pytest.raises(ImmutableError):
        store.discard(sid)
    assert issubclass(ImmutableError, InvalidStateError)


def test_order_and_ids(store):
    sid = store.create_session()
    store.start(sid)
    ids = [store.add_event(sid, ev(i)) for i in range(50)]
    store.annotate(sid, "now the important part")
    got = store.events(sid)
    assert [e["seq"] for e in got] == list(range(1, 52))
    assert [e["event_id"] for e in got[:50]] == ids
    assert len(set(ids)) == 50
    assert got[-1]["type"] == "annotation"
    assert all(e["session_id"] == sid for e in got)


def test_discard(store):
    sid = store.create_session()
    store.start(sid)
    store.add_event(sid, ev(1))
    store.discard(sid)
    with pytest.raises(KeyError):
        store.state(sid)


@pytest.mark.parametrize("target_kw", [
    {"input_type": "password"},
    {"attributes": {"autocomplete": "one-time-code"}},
    {"attributes": {"data-sensitive": "true"}},
])
def test_sensitive_values_never_in_plaintext(tmp_path, target_kw):
    import hashlib

    from wfcore.store import Store
    secret = "s3cr3t-Value-91"
    db = tmp_path / "wf.db"
    s = Store(str(db))
    sid = s.create_session()
    s.start(sid)
    target = {"tag": "input", "role": "textbox", "name": "PIN", "label": "PIN", "text": "",
              "selector": "#pin", "input_type": "text", "attributes": {}}
    target.update(target_kw)
    s.add_event(sid, ev(1, type="input", value=secret, target=target))
    stored = s.events(sid)[0]["value"]
    assert stored == {"masked": True, "sha256": hashlib.sha256(secret.encode()).hexdigest()}
    s.close()
    for f in tmp_path.iterdir():
        assert secret.encode() not in f.read_bytes(), f.name


def test_survives_kill_9(tmp_path):
    db = tmp_path / "wf.db"
    script = textwrap.dedent(f"""
        import os, signal, sys
        sys.path.insert(0, {os.environ.get("FACTORY_APP_DIR", "")!r})
        from wfcore.store import Store
        s = Store({str(db)!r})
        sid = s.create_session("crash")
        s.start(sid)
        for i in range(200):
            s.add_event(sid, {{"type": "click", "timestamp": i, "url": "http://x", "value": None,
                              "coords": None, "viewport": None, "screenshot": None, "target": None}})
        print(sid, flush=True)
        os.kill(os.getpid(), signal.SIGKILL)
    """)
    r = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, check=False)
    assert r.returncode == -signal.SIGKILL, r.stderr
    sid = r.stdout.strip()
    from wfcore.store import Store
    s = Store(str(db))
    got = s.events(sid)
    assert [e["seq"] for e in got] == list(range(1, 201))
    assert s.state(sid) == "RECORDING"
    s.close()
