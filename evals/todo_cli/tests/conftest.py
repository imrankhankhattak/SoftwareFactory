import os, shutil
from pathlib import Path
import pytest

@pytest.fixture
def app_dir(tmp_path):
    """Copy the built app (path in FACTORY_APP_DIR) into a clean temp dir."""
    src = Path(os.environ["FACTORY_APP_DIR"]) / "todo.py"
    shutil.copy(src, tmp_path / "todo.py")
    return tmp_path
