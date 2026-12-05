import subprocess, sys
from pathlib import Path

def run(cwd, *args):
    return subprocess.run([sys.executable, str(Path(cwd) / "todo.py"), *args],
                          cwd=cwd, capture_output=True, text=True)

def test_add_list_done_rm(app_dir):
    assert run(app_dir, "add", "milk").stdout.strip() == "Added #1"
    assert run(app_dir, "add", "eggs").stdout.strip() == "Added #2"
    assert run(app_dir, "done", "1").stdout.strip() == "Done #1"
    assert run(app_dir, "list").stdout.splitlines() == ["1. [x] milk", "2. [ ] eggs"]
    assert run(app_dir, "rm", "1").stdout.strip() == "Removed #1"
    assert run(app_dir, "add", "tea").stdout.strip() == "Added #3"

def test_unknown_id(app_dir):
    r = run(app_dir, "done", "99")
    assert r.returncode == 1 and "No item #99" in r.stderr
