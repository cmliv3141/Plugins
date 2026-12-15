import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import load_config  # noqa: E402


@pytest.fixture
def cfg(tmp_path):
    c = load_config(ROOT / "config.yaml")
    c["output"]["data_dir"] = str(tmp_path / "data")
    return c


@pytest.fixture
def fixtures():
    return ROOT / "tests" / "fixtures"
