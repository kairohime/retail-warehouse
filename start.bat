@echo off
setlocal
cd /d "%~dp0" || goto fail
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || goto fail
)
".venv\Scripts\python.exe" start.py %* || goto fail
exit /b 0
:fail
echo Не удалось запустить Складно. Проверьте сообщение выше.
pause
exit /b 1
