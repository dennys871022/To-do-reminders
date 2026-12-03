' Runs the sync batch file with no visible window (window style 0). Keep this file ASCII-only.
Set sh = CreateObject("WScript.Shell")
folder = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
args = ""
For Each a In WScript.Arguments
  args = args & " " & a
Next
sh.Run "cmd /c """ & folder & "\run_uniwork_sync.bat""" & args, 0, True
