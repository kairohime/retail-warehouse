"""Публикация локального склада через Cloudflare Quick Tunnel."""
import os
import re
import shutil
import subprocess
from pathlib import Path
from urllib.request import urlopen


def main():
    directory = Path(__file__).resolve().parent / ".tunnel"
    directory.mkdir(exist_ok=True)
    address = directory / "address.txt"
    address.unlink(missing_ok=True)
    executable = os.getenv("CLOUDFLARED_PATH") or shutil.which("cloudflared")
    if not executable:
        raise SystemExit("Укажите путь к cloudflared в CLOUDFLARED_PATH")

    origin = "http://127.0.0.1:5050"
    with urlopen(origin + "/login", timeout=5) as response:
        if "Складно" not in response.read().decode("utf-8"):
            raise SystemExit("На порту 5050 запущен другой сайт")

    command = [executable, "tunnel", "--no-autoupdate", "--url", origin]
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          encoding="utf-8", errors="replace") as process:
        try:
            for line in process.stdout:
                print(line, end="", flush=True)
                match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com\b", line)
                if match:
                    address.write_text(match.group(), encoding="utf-8")
        finally:
            address.unlink(missing_ok=True)
            if process.poll() is None:
                process.terminate()
        raise SystemExit(process.wait())


if __name__ == "__main__":
    main()
