"""Parts A and B keep working: their acceptance tests run again against this build."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import APP_DIR

EVALS = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("part", ["workflow_core_a", "workflow_core_b"])
def test_earlier_parts_still_pass(part):
    tests = EVALS / part / "tests"
    env = {**os.environ, "FACTORY_APP_DIR": APP_DIR or os.getcwd()}
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(tests)],
                       cwd=APP_DIR or os.getcwd(), env=env, capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, f"{part} acceptance tests fail:\n{r.stdout[-4000:]}\n{r.stderr[-2000:]}"
