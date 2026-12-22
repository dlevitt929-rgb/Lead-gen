@echo off
rem Double-click to install, repair or update CUTIQ. Everything stays in this folder.
setlocal
cd /d "%~dp0"
set "UV=0.14.0"
set "SHA=4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"
set "B=%~dp0.runtime\uv-%UV%"
if exist "%B%\uv.exe" goto run
echo Fetching the installer helper (uv)
if not exist "%B%" mkdir "%B%"
if not exist "%B%" goto nowrite
curl.exe -fsSL --retry 3 -o "%B%\uv.zip" "https://github.com/astral-sh/uv/releases/download/%UV%/uv-x86_64-pc-windows-msvc.zip"
if errorlevel 1 goto nonet
powershell -NoProfile -NonInteractive -Command "if ((Get-FileHash -LiteralPath $env:B\uv.zip -Algorithm SHA256).Hash -ne $env:SHA) { exit 1 }; Expand-Archive -LiteralPath $env:B\uv.zip -DestinationPath $env:B -Force"
if errorlevel 1 goto damaged
del "%B%\uv.zip"
:run
set "UV_CACHE_DIR=%~dp0.runtime\cache"
set "UV_PYTHON_INSTALL_DIR=%~dp0.runtime\python"
"%B%\uv.exe" run --no-project --python 3.12 installer\install.py --uv "%B%\uv.exe"
if errorlevel 1 goto stop
if defined CUTIQ_NO_START exit /b 0
echo.
echo Press a key to start CUTIQ.
pause >nul
call "Start CUTIQ (Windows).bat"
exit /b 0
:nowrite
echo This folder cannot be written to. Move the CUTIQ folder to Documents and try again.
goto stop
:nonet
echo No connection to github.com. Check the internet connection and try again.
goto stop
:damaged
del "%B%\uv.zip"
echo The download was damaged. Please try again.
:stop
echo.
pause
exit /b 1
