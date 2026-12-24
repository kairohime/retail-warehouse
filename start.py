"""Запуск из start.bat и проверка уже работающего сервера."""
import os
import socket
import subprocess
import sys
import webbrowser
from http.client import HTTPConnection, HTTPException
from pathlib import Path

HOST = "127.0.0.1"
PORT = 5050
URL = f"http://{HOST}:{PORT}/"


def running():
    connection = HTTPConnection(HOST, PORT, timeout=3)
    try:
        connection.request("GET", "/login")
        response = connection.getresponse()
        return response.status == 200 and b"/static/box.svg" in response.read(65536)
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def open_site():
    print("Складно доступно по адресу", URL, flush=True)
    if not webbrowser.open(URL):
        print("Откройте этот адрес в браузере.")


def run_server(app, request_limit, open_browser=False):
    from waitress import serve

    # В Windows Waitress может занять порт повторно. Сначала занимаем его сами.
    try:
        listener = socket.create_server((HOST, PORT))
    except OSError:
        if running():
            if open_browser:
                open_site()
            else:
                print("Складно уже запущено", URL)
            return
        raise SystemExit(f"Не удалось занять порт {PORT}. Проверьте, какая программа его использует.")
    with listener:
        listener.setblocking(False)
        if open_browser:
            print("Оставьте это окно открытым. Для остановки нажмите Ctrl+C.")
            open_site()
        serve(app, sockets=[listener], max_request_body_size=request_limit)


def main():
    os.chdir(Path(__file__).resolve().parent)
    demo = "demo" in sys.argv[1:]
    if running():
        if demo:
            subprocess.run([sys.executable, "demo.py"], check=True)
        open_site()
        return

    python = sys.executable
    subprocess.run([python, "-m", "pip", "install", "--disable-pip-version-check",
                    "-r", "requirements.txt"], check=True)
    if Path(".pgdata/PG_VERSION").exists() or not Path(".env").exists():
        subprocess.run([python, "local_db.py"], check=True)
    subprocess.run([python, "-m", "flask", "init-db"], check=True)
    if demo:
        subprocess.run([python, "demo.py"], check=True)

    from app import app, PROFILE_REQUEST_LIMIT
    run_server(app, PROFILE_REQUEST_LIMIT, open_browser=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
