import os
import re
import secrets
from pathlib import Path

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session
from flask.sessions import SecureCookieSessionInterface
from flask_limiter import Limiter
from werkzeug.security import check_password_hash, generate_password_hash

import database

accounts = Blueprint("accounts", __name__)
limiter = Limiter(key_func=lambda: request.headers.get("CF-Connecting-IP") or request.remote_addr,
                  storage_uri="memory://")


class SessionCookie(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return request.is_secure or request.host.split(":")[0] not in ("localhost", "127.0.0.1")


def create_admin(db):
    if not db.execute("SELECT id FROM users WHERE is_admin").fetchone():
        password = os.environ["ADMIN_PASSWORD"]
        if len(password) < 10 or password == "CHANGE_ME":
            raise ValueError("Для ADMIN_PASSWORD нужно минимум 10 символов")
        db.execute("""
            INSERT INTO users (username, password_hash, is_admin, status)
            VALUES ('admin', %s, true, 'active')
        """, (generate_password_hash(password),))


@accounts.before_app_request
def check_access():
    if request.endpoint == "static":
        return
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(24)
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400, "Обновите страницу и повторите попытку.")

    g.user = None
    if "user_id" in session:
        with database.connect() as db:
            g.user = db.execute("""
                SELECT id, username, is_admin FROM users
                WHERE id=%s AND status='active' AND session_version=%s
            """, (session["user_id"], session["version"])).fetchone()
        if not g.user:
            session.pop("user_id")
    if request.endpoint in ("accounts.login", "accounts.register"):
        if g.user:
            return redirect("/")
    elif not g.user:
        return redirect("/login")


@accounts.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        if not re.fullmatch(r"[a-zа-яё0-9._-]{3,32}", username):
            flash("Логин должен содержать от 3 до 32 букв, цифр или знаков . _ -", "error")
        elif not 10 <= len(password) <= 128 or not password.strip():
            flash("Длина пароля от 10 до 128 символов.", "error")
        elif password != request.form.get("confirm"):
            flash("Пароли не совпадают.", "error")
        else:
            with database.connect() as db:
                user = db.execute("""
                    INSERT INTO users (username, password_hash) VALUES (%s, %s)
                    ON CONFLICT (username) DO NOTHING RETURNING id
                """, (username, generate_password_hash(password))).fetchone()
            if user:
                flash("Заявка отправлена. Войти можно после подтверждения администратором.", "success")
                return redirect("/login")
            flash("Этот логин уже занят.", "error")
    return render_template("login.html", registration=True)


@accounts.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        with database.connect() as db:
            user = db.execute("SELECT * FROM users WHERE username=%s", (username,)).fetchone()
        if not user or not check_password_hash(user["password_hash"], password):
            flash("Неверный логин или пароль.", "error")
        elif user["status"] == "pending":
            flash("Заявка ожидает подтверждения администратора.", "error")
        elif user["status"] == "blocked":
            flash("Доступ закрыт администратором.", "error")
        else:
            session.clear()
            session.permanent = True
            session["user_id"] = user["id"]
            session["version"] = user["session_version"]
            return redirect("/")
    return render_template("login.html", registration=False)


@accounts.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


@accounts.get("/users")
def users():
    if not g.user["is_admin"]:
        abort(403)
    with database.connect() as db:
        rows = db.execute("""
            SELECT id, username, status, created_at FROM users WHERE NOT is_admin
            ORDER BY (status = 'pending') DESC, created_at DESC
        """).fetchall()
    address = Path(".tunnel/address.txt")
    link = address.read_text(encoding="utf-8").strip() if address.is_file() else ""
    if not re.fullmatch(r"https://[a-z0-9-]+\.trycloudflare\.com", link):
        link = ""
    return render_template("users.html", rows=rows, link=link)


@accounts.post("/users/<int:user_id>")
def change_access(user_id):
    if not g.user["is_admin"]:
        abort(403)
    status = request.form.get("status")
    if status not in ("active", "blocked"):
        abort(400)
    # При блокировке ранее выданные сессии перестают действовать.
    with database.connect() as db:
        row = db.execute("""
            UPDATE users SET status=%s, session_version=session_version+1
            WHERE id=%s AND NOT is_admin RETURNING username
        """, (status, user_id)).fetchone()
    if not row:
        abort(404)
    flash("Доступ обновлён для " + row["username"], "success")
    return redirect("/users")
