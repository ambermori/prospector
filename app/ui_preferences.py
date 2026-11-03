"""Application-wide UI preferences, independent of the active brand."""
from app import client_state
from app.config import DATA_DIR

PATH = DATA_DIR / "ui_preferences.json"


def load():
    data = client_state.load_state(PATH)
    if not isinstance(data, dict):
        data = {}
    return {"language": "zh" if data.get("language") == "zh" else "en"}


def save(language):
    if language not in ("en", "zh"):
        raise ValueError("Unsupported language")
    data = {"language": language}
    client_state.save_state(PATH, data)
    return data
