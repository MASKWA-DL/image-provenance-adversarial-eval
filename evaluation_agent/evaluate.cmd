@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
"..\.venv\Scripts\python.exe" -B -X utf8 -u src\deepseek.py --gui --open %*
if errorlevel 1 pause
