' ==========================================================================
'  WhaleChan 后端 - 后台静默启动（无窗口）
'  供「开机自启」调用；也可手动双击
' ==========================================================================
Option Explicit

Dim fso, shell, scriptDir, proj, backend, pyExe, cmd, exitCode

Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
proj = fso.GetParentFolderName(fso.GetParentFolderName(scriptDir))
backend = proj & "\backend"
pyExe = backend & "\.venv\Scripts\pythonw.exe"

If Not fso.FileExists(pyExe) Then
    MsgBox "找不到虚拟环境: " & pyExe & vbCrLf & "请确认 .venv 已创建", 16, "WhaleChan 启动失败"
    WScript.Quit 1
End If

shell.CurrentDirectory = backend

' 用 Chr(34) 代替双引号，避免 VBS 字符串转义问题
cmd = Chr(34) & pyExe & Chr(34) & " main.py run --env=dev"

On Error Resume Next
exitCode = shell.Run(cmd, 0, False)
If Err.Number <> 0 Then
    MsgBox "启动失败: " & Err.Description & vbCrLf & "错误码: 0x" & Hex(Err.Number), 16, "WhaleChan 启动失败"
    WScript.Quit 1
End If
On Error GoTo 0

WScript.Sleep 5000

' 检查进程是否已启动
Dim wmi, procs, found
Set wmi = GetObject("winmgmts://./root/cimv2")
Set procs = wmi.ExecQuery("SELECT * FROM Win32_Process WHERE Name='pythonw.exe'")
found = False
Dim p
For Each p In procs
    If InStr(p.CommandLine, "main.py") > 0 Then
        found = True
        Exit For
    End If
Next

If Not found Then
    MsgBox "后端进程未能启动" & vbCrLf & "请检查 backend\logs\fastapiadmin.log 查看错误", 48, "WhaleChan 启动警告"
End If
