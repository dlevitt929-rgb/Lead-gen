@echo off
cd /d "%~dp0"
if not exist ".runtime\electron\electron.exe" (
  echo CUTIQ is not installed yet. Open "Install CUTIQ (Windows).bat" first.
  pause
  exit /b 1
)
start "" ".runtime\electron\electron.exe" "%~dp0app"
