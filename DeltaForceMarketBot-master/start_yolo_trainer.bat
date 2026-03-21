@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
    ".venv\Scripts\pythonw.exe" ".\yolo_trainer.pyw"
    goto :eof
)

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" ".\yolo_trainer.pyw"
    goto :eof
)

echo Missing .venv\Scripts\python.exe
echo Run setup.ps1 first.
pause
