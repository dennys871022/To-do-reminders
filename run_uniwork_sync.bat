@echo off
rem 每天由 Windows 工作排程器執行：抓 uniwork 昨天的出勤 -> 寫進 Google 試算表 WorkHours
cd /d "%~dp0"
echo ===== %date% %time% ===== >> sync_log.txt
python uniwork_sync.py >> sync_log.txt 2>&1
