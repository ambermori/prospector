"""入口。照抄 lesson_formatter 的 app/main.py（它又是从 meal_log 裁的），没有 Flask / SQLite / 端口：
pywebview 直接加载本地的 static/index.html，页面通过 js_api（app/api.py::Api）调 Python。

    python -m app.main              # 前台启动（有控制台，看得到日志）
    wscript scripts/start_app.vbs   # 静默启动（没有控制台窗口）

照抄 meal_log、别改掉的几件事：
1. `loaded` 里无条件 ShowWindow + 抢前台（`_show_and_focus`），防 .vbs 传 SW_HIDE / 最小化启动。
2. pywebview 的 icon= 在 Windows 任务栏上不生效，得用 WM_SETICON 自己发一次。
3. 第一次打开的尺寸按工作区算并居中（`_default_geometry`），这台机器 200% 缩放，写死会压到任务栏。
"""
import os
import sys

import webview

from app import window_state
from app.api import Api
from app.app_id import set_process_app_id
from app.config import APP_NAME, ICON_PATH, INDEX_PATH, LOG_DIR

_DEFAULT_SIZE = (1400, 900)
_MIN_SIZE = (1000, 640)


def _setup_logging() -> None:
    """pythonw 下没有 stdout，print 会直接抛异常。"""
    if sys.stdout is not None and "pythonw" not in sys.executable.lower():
        return
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        log = open(LOG_DIR / "app.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    except OSError:
        sys.stdout = sys.stderr = open(os.devnull, "w")


def _force_taskbar_icon(hwnd: int, icon_path: str) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        IMAGE_ICON, WM_SETICON = 1, 0x0080
        LR_LOADFROMFILE, LR_DEFAULTSIZE = 0x10, 0x40
        big = user32.LoadImageW(0, icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        small = user32.LoadImageW(0, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if big:
            user32.SendMessageW(hwnd, WM_SETICON, 1, big)
        if small:
            user32.SendMessageW(hwnd, WM_SETICON, 0, small)
    except Exception:
        pass


def _show_and_focus(hwnd: int) -> bool:
    """把窗口真正显示出来并拿到前台（照抄 meal_log / cv_tailor）。"""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        SW_SHOW, SW_RESTORE = 5, 9
        user32.ShowWindow(hwnd, SW_RESTORE if user32.IsIconic(hwnd) else SW_SHOW)

        # 光 SetForegroundWindow 经常不生效：Windows 不让后台进程抢前台。
        # 先把自己的输入队列挂到当前前台线程上，系统就允许置前；用完立刻解开。
        fg = user32.GetForegroundWindow()
        mine = user32.GetWindowThreadProcessId(hwnd, None)
        other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(other and mine and other != mine and user32.AttachThreadInput(mine, other, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(mine, other, False)
        return True
    except Exception as e:
        print(f"Could not bring the window to the front (click it in the taskbar): {e}")
        return False


def _focus_existing_window() -> bool:
    """单实例：已经有一个开着时把它叫到前台，不再开第二个。

    没有端口可 ping，只靠窗口：标题正好是 APP_NAME、窗口类是 WinForms 的（pywebview）、
    属于别的进程——免得把恰好同名的资源管理器窗口拎到前面来。
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        me = os.getpid()
        hits = []

        def visit(hwnd, _lparam):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if buf.value == APP_NAME:
                    cls = ctypes.create_unicode_buffer(128)
                    user32.GetClassNameW(hwnd, cls, 128)
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    if cls.value.startswith("WindowsForms") and pid.value != me:
                        hits.append(hwnd)
            return True

        proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(visit)
        user32.EnumWindows(proc, 0)
        for hwnd in hits:
            if _show_and_focus(hwnd):
                return True
    except Exception as e:
        print(f"Could not find the open window, opening another one: {e}")
    return False


def _geometry(window):
    try:
        return int(window.x), int(window.y), int(window.width), int(window.height)
    except Exception:
        return 0, 0, 0, 0


def _default_geometry() -> dict:
    """第一次打开（没存过位置）时：放进工作区（不压任务栏）并居中。"""
    w, h = _DEFAULT_SIZE
    if sys.platform != "win32":
        return {"width": w, "height": h}
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
        # pywebview 的尺寸是逻辑像素；进程是 DPI 感知的，这里拿到的是物理像素
        scale = ctypes.windll.user32.GetDpiForSystem() / 96 or 1
        left, top = rect.left / scale, rect.top / scale
        area_w, area_h = (rect.right - rect.left) / scale, (rect.bottom - rect.top) / scale
        w = int(min(w, area_w - 40))
        h = int(min(h, area_h - 40))
        return {"width": w, "height": h,
                "x": int(left + (area_w - w) / 2), "y": int(top + (area_h - h) / 2)}
    except Exception:
        return {"width": w, "height": h}


def open_app_window(remember_geometry: bool = True):
    """建窗口并挂好事件，返回 window；调用方自己 webview.start()。

    remember_geometry=False 给验证脚本用：别把测试窗口的位置写进用户的 client_state.json。
    """
    icon = str(ICON_PATH) if ICON_PATH.exists() else None
    geometry = (window_state.load_window_geometry() if remember_geometry else {}) or _default_geometry()
    kwargs = {
        "width": geometry.get("width", _DEFAULT_SIZE[0]),
        "height": geometry.get("height", _DEFAULT_SIZE[1]),
        "min_size": _MIN_SIZE,
        "text_select": True,
        "js_api": Api(),
    }
    if "x" in geometry and "y" in geometry:
        kwargs["x"], kwargs["y"] = geometry["x"], geometry["y"]

    window = webview.create_window(APP_NAME, str(INDEX_PATH), **kwargs)

    def on_loaded():
        hwnd = 0
        try:
            hwnd = window.native.Handle.ToInt32()
        except Exception:
            pass
        if icon:
            _force_taskbar_icon(hwnd, icon)
        _show_and_focus(hwnd)

    window.events.loaded += on_loaded
    if remember_geometry:
        window.events.moved += lambda *a: window_state.schedule_save(
            **dict(zip(("x", "y"), _geometry(window)[:2]))
        )
        window.events.resized += lambda *a: window_state.schedule_save(
            **dict(zip(("width", "height"), _geometry(window)[2:]))
        )
        window.events.closing += window_state.flush_now
    return window


def main() -> None:
    _setup_logging()
    set_process_app_id()
    if _focus_existing_window():
        print("Already running; bringing the existing window to the front.")
        return

    open_app_window()
    icon = str(ICON_PATH) if ICON_PATH.exists() else None
    webview.start(icon=icon, private_mode=True)
    window_state.flush_now()
    os._exit(0)


if __name__ == "__main__":
    main()
