"""记住窗口关闭前的位置和大小，下次打开时恢复到原处，而不是每次都被系统扔到
默认位置（用户反馈过窗口总是偏左，每次都要手动挪到中间）。

跟前端共用同一个 client_state.json（见 app/client_state.py），存在独立的
"window" 字段里，不会跟前端保存的 quiz/theme 等字段互相覆盖——PUT /api/client-state
和这里的保存都是"读整个文件 -> 只更新自己那部分 key -> 写回整个文件"，两边只要不是
严格同一瞬间写，就不会互相打架。
"""
import threading

from app.client_state import load_state, save_state
from app.config import CLIENT_STATE_PATH

_SAVE_DELAY = 0.6  # 拖动/缩放窗口时事件会连续触发很多次，防抖一下再落盘
_GEO_KEYS = ("x", "y", "width", "height")

# Windows 把窗口最小化时，moved/resized 事件会报告一个类似 (-32000, -32000)
# 的哨兵坐标（这里实测拿到的是 -16000，可能是这台机器的 DPI 缩放换算过的版本）。
# 之前没有过滤，这个假坐标就被当成"用户真实挪动到的位置"存进了 client_state.json，
# 下次启动窗口开在屏幕外，看起来就像"打不开"。这里给 x/y/width/height 都设一个
# 合理范围，超出范围的值一律当成无效数据丢弃，不落盘、也不采信旧数据。
_MIN_XY, _MAX_XY = -3000, 20000
_MIN_SIZE, _MAX_SIZE = 200, 20000


def _valid_geo_value(key: str, value) -> bool:
    if not isinstance(value, int) or isinstance(value, bool):
        return False
    if key in ("x", "y"):
        return _MIN_XY <= value <= _MAX_XY
    return _MIN_SIZE <= value <= _MAX_SIZE


_lock = threading.Lock()
_timer = None
_pending = {}


def load_window_geometry() -> dict:
    state = load_state(CLIENT_STATE_PATH)
    geo = state.get("window")
    if not isinstance(geo, dict):
        return {}
    if not all(_valid_geo_value(k, geo.get(k)) for k in _GEO_KEYS):
        return {}
    return {k: geo[k] for k in _GEO_KEYS}


def _flush() -> None:
    global _timer
    with _lock:
        patch = dict(_pending)
        _pending.clear()
        _timer = None
    if not patch:
        return
    state = load_state(CLIENT_STATE_PATH)
    geo = state.get("window")
    geo = dict(geo) if isinstance(geo, dict) else {}
    geo.update(patch)
    state["window"] = geo
    save_state(CLIENT_STATE_PATH, state)


def schedule_save(**patch) -> None:
    global _timer
    patch = {k: v for k, v in patch.items() if _valid_geo_value(k, v)}
    if not patch:
        return
    with _lock:
        _pending.update(patch)
        if _timer is not None:
            _timer.cancel()
        _timer = threading.Timer(_SAVE_DELAY, _flush)
        _timer.daemon = True
        _timer.start()


def flush_now() -> None:
    global _timer
    with _lock:
        if _timer is not None:
            _timer.cancel()
            _timer = None
    _flush()
