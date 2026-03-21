@echo off
setlocal
cd /d "%~dp0"

set "PYTHONW=%~dp0.venv\Scripts\pythonw.exe"
set "PYTHON=%~dp0.venv\Scripts\python.exe"
set "APP=%~dp0launcher_gui.pyw"

if exist "%PYTHONW%" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%PYTHONW%' -ArgumentList '\"%APP%\"' -WorkingDirectory '%~dp0' -Verb RunAs"
    exit /b 0
)

if exist "%PYTHON%" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%PYTHON%' -ArgumentList '\"%APP%\"' -WorkingDirectory '%~dp0' -Verb RunAs"
    exit /b 0
)

echo 找不到可用的 Python，請先完成 .venv 安裝。
pause
