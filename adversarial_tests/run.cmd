@echo off
setlocal
pushd "%~dp0"
if not exist "..\.venv\Scripts\python.exe" (
  echo Missing sibling .venv. See README.md
  popd
  exit /b 3
)
"..\.venv\Scripts\python.exe" -B -X utf8 -u run.py
set "RC=%ERRORLEVEL%"
echo Execution exit code %RC%. See runs for reports.
popd
exit /b %RC%
