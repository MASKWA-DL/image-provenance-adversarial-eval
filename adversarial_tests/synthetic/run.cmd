@echo off
setlocal
pushd "%~dp0"
if not exist "..\..\.venv\Scripts\python.exe" (
  echo Missing repository .venv. See adversarial_tests README.
  popd
  exit /b 3
)
if not exist "samples\manifest.json" (
  "..\..\.venv\Scripts\python.exe" -B -X utf8 samples.py
  if errorlevel 1 (
    popd
    exit /b 1
  )
)
"..\..\.venv\Scripts\python.exe" -B -X utf8 -u run.py
set "RC=%ERRORLEVEL%"
echo Execution exit code %RC%. See runs for reports.
popd
exit /b %RC%
