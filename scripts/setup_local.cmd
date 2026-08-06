@echo off
setlocal
cd /d "%~dp0\.."

if not exist ".venv\Scripts\python.exe" (
    echo Creating local Python environment...
    py -3.12 -m venv .venv
    if errorlevel 1 goto :error
)

.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :error
.venv\Scripts\python.exe -m pip install -e .
if errorlevel 1 goto :error

echo Kent local installation is complete.
exit /b 0

:error
echo Kent installation failed. Review the messages above.
pause
exit /b 1
