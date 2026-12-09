@echo off
rem Poll job run every minute by Windows Task Scheduler (keep this file ASCII-only).
rem Only writes to sync_log.txt when there is something to report.
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
python uniwork_sync.py --poll >> sync_log.txt 2>&1
