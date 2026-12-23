@echo off
setlocal
pushd "%~dp0"
"..\.venv\Scripts\python.exe" -B -X utf8 -u combined\combine.py %*
if errorlevel 1 (
  popd
  exit /b 1
)
popd
exit /b 0
