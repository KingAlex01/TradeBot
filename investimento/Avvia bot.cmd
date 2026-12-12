@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" monitor.pyw
) else (
    python monitor.pyw
)
if errorlevel 1 pause
