import pytest
from app import ui_preferences
from app.api import Api


def test_preferences_survive_reload_and_reject_invalid_language(tmp_path, monkeypatch):
    monkeypatch.setattr(ui_preferences, "PATH", tmp_path / "ui.json")
    assert ui_preferences.load() == {"language": "en"}
    api = Api()
    assert api.save_ui_preferences("zh") == {"language": "zh"}
    assert Api().get_ui_preferences() == {"language": "zh"}
    with pytest.raises(ValueError):
        api.save_ui_preferences("fr")
    assert ui_preferences.load()["language"] == "zh"


def test_invalid_preferences_recover(tmp_path, monkeypatch):
    path = tmp_path / "ui.json"
    monkeypatch.setattr(ui_preferences, "PATH", path)
    for content in ["broken", "[]", '{"language":"fr"}']:
        path.write_text(content)
        assert ui_preferences.load()["language"] == "en"


@pytest.fixture
def guide_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(Api, "GUIDE_DIR", tmp_path / "guide")
    return tmp_path / "guide"


def test_guide_language(guide_dir):
    api = Api()
    assert "From a target customer to a sales conversation" in api.get_playbook("en")
    assert "从目标客户到可以开始的销售对话" in api.get_playbook("zh")


def test_custom_guide_save_and_reset(guide_dir):
    api = Api()
    assert api.get_playbook_source("en")["custom"] is False
    html = api.save_playbook("en", "# My own guide\n\n- step one")
    assert "<h1>My own guide</h1>" in html
    assert "My own guide" in api.get_playbook("en")
    assert api.get_playbook_source("en") == {"text": "# My own guide\n\n- step one", "custom": True}
    # 中文版不受影响，项目里的默认版没被改
    assert "从目标客户到可以开始的销售对话" in api.get_playbook("zh")
    assert "My own guide" not in (Api._playbook_paths("en")[0]).read_text(encoding="utf-8")
    assert "From a target customer" in api.reset_playbook("en")
    assert not (guide_dir / "PLAYBOOK.md").exists()
    assert api.get_playbook_source("en")["custom"] is False
