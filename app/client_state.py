"""前端的抽背进度/字号/主题这类跨次启动要记住的小状态，存成一个 JSON 文件。

不用浏览器 localStorage：pywebview 用一次性 profile（private_mode=True），
浏览器那边什么都不会留下，所有需要跨次启动保留的状态都走这个文件。
"""
import json
from pathlib import Path


def load_state(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def save_state(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
