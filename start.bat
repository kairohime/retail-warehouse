@echo off
cd /d "%~dp0"
chcp 65001 >nul
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || goto fail
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt || goto fail
if exist ".pgdata\PG_VERSION" (
  "%PY%" local_db.py || goto fail
) else if not exist ".env" (
  "%PY%" local_db.py || goto fail
)
"%PY%" -m flask init-db || goto fail
if "%1"=="demo" "%PY%" demo.py
echo http://127.0.0.1:5050
echo Login password = ADMIN_PASSWORD in .env
"%PY%" app.py
:fail
pause
