"""Optional Windows helper for a separate, local PostgreSQL instance."""
import os
import secrets
import shutil
import subprocess
from pathlib import Path

os.chdir(Path(__file__).parent)
folder = Path(os.environ.get("PG_BIN") or shutil.which("pg_ctl") or r"D:\postgree\bin")
if folder.is_file():
    folder = folder.parent
if not (folder / "pg_ctl.exe").exists():
    raise SystemExit("Set PG_BIN to your PostgreSQL bin directory.")

def pg(program, *args, **kwargs):
    subprocess.run([folder / (program + ".exe"), *args], check=True, **kwargs)

if not Path(".pgdata/PG_VERSION").exists():
    if Path(".env").exists():
        raise SystemExit("Existing .env found. Use your configured DB or move .env first.")
    password = secrets.token_hex(18)
    Path(".pgpass").write_text(password, encoding="ascii")
    try:
        pg("initdb", "-D", ".pgdata", "-U", "local_admin", "-A", "scram-sha-256",
           "--pwfile=.pgpass", "--locale=C", "-E", "UTF8")
    finally:
        Path(".pgpass").unlink(missing_ok=True)
    Path(".env").write_text(
        f"DATABASE_URL=postgresql://warehouse:{secrets.token_hex(18)}@127.0.0.1:55432/warehouse\n"
        f"SECRET_KEY={secrets.token_hex(32)}\nADMIN_PASSWORD={secrets.token_urlsafe(18)}\n"
        f"LOCAL_DB_ADMIN={password}\n", encoding="ascii")

if subprocess.run([folder / "pg_ctl.exe", "status", "-D", ".pgdata"]).returncode == 3:
    pg("pg_ctl", "start", "-D", ".pgdata", "-l", "postgres.log",
       "-o", "-h 127.0.0.1 -p 55432", "-w")

from dotenv import dotenv_values
import psycopg
from urllib.parse import urlparse
config = dotenv_values(".env")
with psycopg.connect(host="127.0.0.1", port=55432, dbname="postgres", user="local_admin",
                     password=config["LOCAL_DB_ADMIN"], autocommit=True) as db:
    if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='warehouse'").fetchone():
        db.execute(psycopg.sql.SQL("CREATE ROLE warehouse LOGIN PASSWORD {}").format(
            psycopg.sql.Literal(urlparse(config["DATABASE_URL"]).password)))
    if not db.execute("SELECT 1 FROM pg_database WHERE datname='warehouse'").fetchone():
        db.execute("CREATE DATABASE warehouse OWNER warehouse")
print("Local PostgreSQL ready.")
