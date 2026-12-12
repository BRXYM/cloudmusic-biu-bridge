@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" goto setup
if not exist ".runtime\biu\dist\web\index.html" goto setup
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py"
exit /b 0

:setup
echo Run setup.ps1 from this folder before opening the bridge.
pause
exit /b 1
