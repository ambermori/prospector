' 静默启动（没有控制台窗口）。桌面 / 开始菜单快捷方式：wscript.exe "...\start_app.vbs"
' 日志由程序自己写到 logs\app.log（见 app/main.py 的 _setup_logging）。
'
' Run 的第二个参数必须是 1，不能是 0：0 是 SW_HIDE，会经 STARTUPINFO 传给 pythonw，
' WinForms 照办，把应用自己的主窗口藏起来——进程在跑、端口通，就是看不见窗口。
' （兄弟项目的 .vbs 都写的 0，cv_tailor 在 2026-09-21 栽过。pythonw 本来就没有控制台。）
Dim WshShell, fso, projectDir

Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")

projectDir = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
WshShell.CurrentDirectory = projectDir

WshShell.Run "pythonw -m app.main", 1, False
