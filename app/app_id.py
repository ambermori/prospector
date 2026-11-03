"""任务栏分组用的 AppUserModelID。

本程序实际是 pythonw.exe 在跑，默认会被任务栏当成"Python"：固定到任务栏会固定成
裸的 pythonw.exe，点它什么也打不开。给进程设一个固定的 AppUserModelID，并且让开始菜单
里的快捷方式带上同一个 ID（见 app/autostart.py），任务栏就会：
- 把运行中的窗口和开始菜单快捷方式认成同一个程序，图标用快捷方式的图标；
- 右键窗口按钮"固定到任务栏"时，固定的是那个快捷方式（能正常启动本程序）。

必须在创建任何窗口之前调用。
"""
import ctypes
import sys

from app.config import APP_USER_MODEL_ID


def set_process_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP_USER_MODEL_ID))
    except Exception as e:
        print(f"Could not set the AppUserModelID (taskbar grouping may be off): {e}")


def allow_any_foreground() -> None:
    """第二个实例（用户刚点的任务栏图标，拥有前台权限）把前台权限让给已在运行的实例，
    这样那边的窗口弹出来时能真正拿到焦点，而不是只在任务栏上闪。"""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
    except Exception:
        pass
