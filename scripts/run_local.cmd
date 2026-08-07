@echo off
setlocal
cd /d "%~dp0\.."

if not exist ".venv\Scripts\python.exe" (
    echo Local environment not found. Run scripts\setup_local.cmd first.
    goto :error
)
if not defined TELEGRAM_BOT_TOKEN (
    echo TELEGRAM_BOT_TOKEN is not configured.
    goto :error
)
if not defined OPENAI_API_KEY (
    echo OPENAI_API_KEY is not configured.
    goto :error
)
if not defined KENT_RUNTIME_MODE set "KENT_RUNTIME_MODE=fast_test"

.venv\Scripts\python.exe -m kent.doctor
if errorlevel 1 goto :error
.venv\Scripts\python.exe -m kent
if errorlevel 1 goto :error
exit /b 0

:error
echo Kent could not start. Review the safe diagnostic messages above.
pause
exit /b 1
