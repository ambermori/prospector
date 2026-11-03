from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
LOG_DIR = ROOT_DIR / "logs"
STATIC_DIR = ROOT_DIR / "app" / "static"
INDEX_PATH = STATIC_DIR / "index.html"
ICON_PATH = STATIC_DIR / "icon.ico"
CLIENT_STATE_PATH = DATA_DIR / "client_state.json"
LAUNCHER_PATH = ROOT_DIR / "scripts" / "start_app.vbs"
CONFIG_PATH = ROOT_DIR / "config" / "config.yaml"
SECRETS_PATH = ROOT_DIR / "config" / "secrets.yaml"

# 各品牌的数据路径见 app/brands.py

APP_NAME = "Prospector"  # 窗口标题，单实例也靠它找已经开着的窗口
# 任务栏靠这个 ID 把"运行中的窗口"和"固定的快捷方式"认成同一个程序（见 app/app_id.py）
APP_USER_MODEL_ID = "XW.Prospector"

DATA_DIR.mkdir(parents=True, exist_ok=True)


def load_settings() -> dict:
    """AIHubMix 配置。每次发请求前现读，改了 yaml 不用重启。"""
    import yaml

    s = {}
    for path in (CONFIG_PATH, SECRETS_PATH):
        try:
            s.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        except (OSError, yaml.YAMLError):
            pass
    prices = s.get("prices") or {}
    return {
        "base_url": s.get("aihubmix_base_url", "https://aihubmix.com/v1").rstrip("/"),
        "api_key": s.get("aihubmix_api_key", ""),
        "search_model": s.get("search_model", "gpt-6-sol"),
        "writing_model": s.get("writing_model", "gpt-6-luna"),
        "search_effort": s.get("search_effort", "low"),
        "writing_effort": s.get("writing_effort", "low"),
        "search_context_size": s.get("search_context_size", "medium"),
        "concurrency": max(1, int(s.get("concurrency", 3))),
        "timeout": int(s.get("timeout_seconds", 240)),
        "prices": prices,
    }
