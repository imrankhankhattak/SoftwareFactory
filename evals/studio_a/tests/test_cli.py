"""`python -m wfcore serve` starts the studio."""
import os
import subprocess
import sys
import time

import httpx
from conftest import APP_DIR, free_port


def test_serve_starts_studio(tmp_path):
    port = free_port()
    db = tmp_path / "cli.db"
    env = {**os.environ, "PYTHONPATH": APP_DIR or os.getcwd()}
    proc = subprocess.Popen([sys.executable, "-m", "wfcore", "serve", "--db", str(db), "--port", str(port),
                             "--headless"], cwd=str(tmp_path), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.time() + 30
        while True:
            assert proc.poll() is None, proc.stdout.read()
            try:
                r = httpx.get(f"{base}/", timeout=1)
                break
            except httpx.HTTPError:
                assert time.time() < deadline, "serve did not answer within 30 s"
                time.sleep(0.2)
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert httpx.get(f"{base}/workflows").json() == []
        assert httpx.get(f"{base}/recordings").json() == []
        assert db.exists(), "--db is used"
    finally:
        proc.terminate()
        try:
            out, _ = proc.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, _ = proc.communicate()
    assert f"wfcore studio: http://127.0.0.1:{port}/" in out
