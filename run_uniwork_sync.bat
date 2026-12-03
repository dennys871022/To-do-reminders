@echo off
rem Daily job run by Windows Task Scheduler (keep this file ASCII-only).
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
echo ===== %date% %time% ===== >> sync_log.txt
python uniwork_sync.py %* >> sync_log.txt 2>&1
