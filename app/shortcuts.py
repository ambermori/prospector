"""桌面 + 开始菜单快捷方式。从 wechat_self/app/autostart.py 裁下来的：
去掉了"和真微信重名"那套保护和开机自启，只留建快捷方式 + 写 AppUserModelID。

- 通过 PowerShell 子进程调 WScript.Shell，不引入 pywin32；脚本走 -EncodedCommand
  （UTF-16LE base64），中文文件名不会乱码。
- 目标是 wscript.exe、参数是 start_app.vbs：直接以 .vbs 为目标的快捷方式不能固定到任务栏。
- 开始菜单那个快捷方式带上和进程一样的 AppUserModelID，任务栏才会把运行中的窗口和它认成
  同一个程序（图标对、"固定到任务栏"能用）。桌面那个也带上，无害。
"""
import base64
import os
import subprocess
import sys
from pathlib import Path

from app.config import APP_NAME, APP_USER_MODEL_ID, ICON_PATH, LAUNCHER_PATH, ROOT_DIR

SHORTCUT_NAME = f"{APP_NAME}.lnk"
DESCRIPTION = "B2B prospecting for any brand: company pool, verified contacts, outreach and lead prioritisation"

_SET_AUMID_CSHARP = r'''
using System;
using System.Runtime.InteropServices;
public static class ProspectorLnk {
  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  public struct PROPERTYKEY { public Guid fmtid; public uint pid; }
  [StructLayout(LayoutKind.Explicit)]
  public struct PROPVARIANT { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr p; [FieldOffset(16)] public IntPtr p2; }
  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IPropertyStore {
    void GetCount(out uint count);
    void GetAt(uint index, out PROPERTYKEY key);
    void GetValue(ref PROPERTYKEY key, out PROPVARIANT value);
    void SetValue(ref PROPERTYKEY key, ref PROPVARIANT value);
    void Commit();
  }
  [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
  static extern void SHGetPropertyStoreFromParsingName(string path, IntPtr pbc, int flags, ref Guid riid,
      [MarshalAs(UnmanagedType.Interface)] out IPropertyStore store);
  public static void SetAppId(string path, string appId) {
    Guid iid = new Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99");
    IPropertyStore store;
    SHGetPropertyStoreFromParsingName(path, IntPtr.Zero, 2 /* GPS_READWRITE */, ref iid, out store);
    PROPERTYKEY key = new PROPERTYKEY();
    key.fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3");
    key.pid = 5;
    PROPVARIANT value = new PROPVARIANT();
    value.vt = 31; /* VT_LPWSTR */
    value.p = Marshal.StringToCoTaskMemUni(appId);
    try { store.SetValue(ref key, ref value); store.Commit(); }
    finally { Marshal.FreeCoTaskMem(value.p); Marshal.ReleaseComObject(store); }
  }
}
'''


def _ps_quote(value) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _run_powershell(script: str) -> str:
    # PowerShell 的 stdout 默认按控制台代码页（这台机器是 GBK）输出，路径里的中文读回来
    # 就是乱码。先把输出编码显式设成 UTF-8，再按 UTF-8 解码。
    script = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n" + script
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    done = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        check=True,
        capture_output=True,
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return done.stdout.decode("utf-8", "replace").strip()


def _wscript_path() -> str:
    return str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wscript.exe")


def folder_expr(special_folder: str) -> str:
    """一段求值为目标文件夹的 PowerShell 表达式（[Environment]::GetFolderPath 的参数）。

    桌面可能被 OneDrive 重定向过，所以交给系统去查，别自己拼路径。
    单独抽成函数是为了让测试能把它指到临时目录，不往用户真实的桌面/开始菜单里扔快捷方式。
    """
    return f"([Environment]::GetFolderPath('{special_folder}'))"


def _create(special_folder: str) -> str:
    """建（或覆盖成最新的）快捷方式，返回 .lnk 的完整路径。"""
    if sys.platform != "win32":
        return ""
    return _run_powershell(
        "$p = (Join-Path " + folder_expr(special_folder) + " " + _ps_quote(SHORTCUT_NAME) + ")\n"
        "New-Item -ItemType Directory -Force (Split-Path $p) | Out-Null\n"
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($p)\n"
        "$s.TargetPath = " + _ps_quote(_wscript_path()) + "\n"
        "$s.Arguments = " + _ps_quote(f'"{LAUNCHER_PATH}"') + "\n"
        "$s.WorkingDirectory = " + _ps_quote(ROOT_DIR) + "\n"
        "$s.IconLocation = " + _ps_quote(f"{ICON_PATH},0") + "\n"
        "$s.Description = " + _ps_quote(DESCRIPTION) + "\n"
        "$s.Save()\n"
        "Add-Type -TypeDefinition @'\n" + _SET_AUMID_CSHARP.strip() + "\n'@\n"
        "[ProspectorLnk]::SetAppId($p, " + _ps_quote(APP_USER_MODEL_ID) + ")\n"
        "Write-Output $p\n"
    )


def create_start_menu_shortcut() -> str:
    return _create("Programs")


def create_desktop_shortcut() -> str:
    return _create("Desktop")
