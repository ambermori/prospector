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


def test_guide_language():
    api = Api()
    assert "From a target customer to a sales conversation" in api.get_playbook("en")
    assert "从目标客户到可以开始的销售对话" in api.get_playbook("zh")
