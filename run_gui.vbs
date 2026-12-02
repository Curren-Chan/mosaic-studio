Dim WshShell, fso, scriptDir
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
scriptDir = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = scriptDir

On Error Resume Next
WshShell.Run "pyw -3 """ & scriptDir & "\main.pyw""", 0, False
If Err.Number <> 0 Then
    Err.Clear
    WshShell.Run "pythonw """ & scriptDir & "\main.pyw""", 0, False
    If Err.Number <> 0 Then
        Err.Clear
        WshShell.Run "cmd /c """ & scriptDir & "\run.bat""", 1, False
    End If
End If
