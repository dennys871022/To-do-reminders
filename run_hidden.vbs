' Runs the sync batch file with no visible window (window style 0). Keep this file ASCII-only.
Set sh = CreateObject("WScript.Shell")
folder = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.Run "cmd /c """ & folder & "\run_uniwork_sync.bat""", 0, True
