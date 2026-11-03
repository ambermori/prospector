import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import brands  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "sample_brand"


@pytest.fixture(autouse=True)
def _isolated_brand(tmp_path, monkeypatch):
    """每个测试一个临时的样本品牌，绝不碰真实的 data/。"""
    root = tmp_path / "_brands"
    monkeypatch.setattr(brands, "ROOT", root)
    monkeypatch.setattr(brands, "ACTIVE_PATH", tmp_path / "_active.json")
    shutil.copytree(FIXTURE, root / "sample-coffee")
    brands.set_active("sample-coffee")
