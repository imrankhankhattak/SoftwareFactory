"""--from: a run can start from an earlier workspace repo instead of an empty one (v0.10)."""
import json
import subprocess

import pytest

from factory import orchestrator, planner
from factory.common import AgentRun


def fake_agent(prompt, workdir, *a, **k):
    fake_agent.prompt = prompt
    (workdir / "features.json").write_text(json.dumps([{"id": "F1", "title": "t", "description": "d",
        "acceptance": ["a"], "depends_on": [], "touches": ["new.py"], "done": False}]))
    (workdir / "progress.md").write_text("# Progress\n- [ ] F1 t\n")
    (workdir / "init.sh").write_text("echo ok\n")
    return AgentRun(ok=True, cost_usd=0.0, turns=1, result="")


CFG = {"model": "m", "planner_model": "p", "small_spec_chars": 0, "max_turns_per_session": 1}


def sh(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(planner, "ROOT", tmp_path)
    monkeypatch.setattr(planner, "run_agent", fake_agent)
    base = tmp_path / "workspace" / "core_a"
    base.mkdir(parents=True)
    sh(base, "git", "init", "-q")
    (base / "app.py").write_text("X = 1\n")
    (base / "features.json").write_text("[]")
    sh(base, "git", "add", "-A")
    sh(base, "git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "feat(F1): app")
    spec = tmp_path / "evals" / "core_b" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("# spec b\n")
    return tmp_path, base, spec


def test_from_keeps_base_code_and_history(root):
    _, base, spec = root
    workdir, _ = planner.plan(spec, CFG, 1000, base)
    assert (workdir / "app.py").read_text() == "X = 1\n"
    assert "feat(F1): app" in sh(workdir, "git", "log", "--oneline")
    assert json.loads((workdir / "features.json").read_text())[0]["touches"] == ["new.py"]
    assert sh(workdir, "git", "remote") == ""
    assert "Extend that code" in fake_agent.prompt


def test_without_from_starts_empty(root):
    _, _, spec = root
    workdir, _ = planner.plan(spec, CFG, 1000)
    assert not (workdir / "app.py").exists()
    assert "Extend that code" not in fake_agent.prompt


def test_from_same_workspace_rejected(root):
    tmp, _, spec = root
    with pytest.raises(ValueError):
        planner.plan(spec, CFG, 1000,
                     tmp / "workspace" / "core_b")


def test_parse_args():
    assert orchestrator.parse_args(["s.md", "--from", "a", "--yes"]) == ("s.md", True, "a")
    assert orchestrator.parse_args(["s.md"]) == ("s.md", False, None)
    with pytest.raises(SystemExit):
        orchestrator.parse_args(["s.md", "--from"])


def test_summarize_failures_keeps_steps_before_failure():
    from factory.planner import summarize_failures
    log = ("______ test_x ______\n    def test_x():\n        click()\n>       assert a == b\n"
           "E       AssertionError: 1 != 2\n\nother.py:9: AssertionError\n"
           "FAILED tests/t.py::test_x - AssertionError\n1 failed")
    out = summarize_failures(log)
    assert out.splitlines() == ["    def test_x():", "        click()", ">       assert a == b",
                                "E       AssertionError: 1 != 2",
                                "FAILED tests/t.py::test_x - AssertionError"]
    assert "______" not in out and "other.py" not in out
