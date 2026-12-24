import os
import re
import secrets
from datetime import date
from io import BytesIO
from pathlib import Path

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, session
from flask.sessions import SecureCookieSessionInterface
from flask_limiter import Limiter
from PIL import Image, ImageOps
from werkzeug.security import check_password_hash, generate_password_hash

import database

accounts = Blueprint("accounts", __name__)
AVATAR_LIMIT = 5 * 1024 * 1024
PROFILE_REQUEST_LIMIT = AVATAR_LIMIT + 32768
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
    if request.endpoint == "accounts.profile" and "user_id" in session:
        request.max_content_length = PROFILE_REQUEST_LIMIT
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(24)
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400, "Обновите страницу и повторите попытку.")

    g.user = None
    if "user_id" in session:
        with database.connect() as db:
            g.user = db.execute("""
                SELECT id, username, display_name, avatar IS NOT NULL AS has_avatar,
                       is_admin, must_change_password FROM users
                WHERE id=%s AND status='active' AND session_version=%s
            """, (session["user_id"], session["version"])).fetchone()
        if not g.user:
            session.pop("user_id")
    if g.user and g.user["must_change_password"]:
        if request.endpoint not in ("accounts.password", "accounts.logout"):
            return redirect("/profile/password")
    elif request.endpoint in ("accounts.login", "accounts.register"):
        if g.user:
            return redirect("/")
    elif not g.user:
        return redirect("/login")


def password_error(password):
    if not 10 <= len(password) <= 128 or not password.strip():
        return "Длина пароля от 10 до 128 символов."
    if password != request.form.get("confirm"):
        return "Пароли не совпадают."


@accounts.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        if not re.fullmatch(r"[a-zа-яё0-9._-]{3,32}", username):
            flash("Логин должен содержать от 3 до 32 букв, цифр или знаков . _ -", "error")
        elif error := password_error(password):
            flash(error, "error")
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
            user = db.execute("""
                SELECT id, password_hash, status, session_version, must_change_password
                FROM users WHERE username=%s
            """, (username,)).fetchone()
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
            return redirect("/profile/password" if user["must_change_password"] else "/")
    return render_template("login.html", registration=False)


@accounts.post("/logout")
def logout():
    session.clear()
    return redirect("/login")


def webp(image):
    image.info.clear()
    output = BytesIO()
    image.save(output, "WEBP", quality=88)
    return output.getvalue()


def prepare_avatar(upload):
    data = upload.read(AVATAR_LIMIT + 1)
    if len(data) > AVATAR_LIMIT:
        raise ValueError("Выберите изображение размером до 5 МБ.")
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 16_000_000:
                raise ValueError("Выберите изображение до 16 мегапикселей.")
            # В списках нужна квадратная миниатюра, в профиле — весь кадр.
            photo = ImageOps.exif_transpose(image)
            photo.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            photo = photo.convert("RGBA")
            thumb = ImageOps.fit(photo, (192, 192), Image.Resampling.LANCZOS)
            return webp(thumb), webp(photo)
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("Не удалось открыть фото. Выберите JPG, PNG или WebP.") from error


def display_name():
    name = request.form.get("display_name", "").strip()
    if len(name) > 60 or (name and not name.isprintable()):
        raise ValueError("Укажите имя до 60 символов без переносов строк.")
    return name or None


@accounts.route("/profile", methods=["GET", "POST"])
def profile():
    if request.method == "POST":
        upload = request.files.get("avatar")
        try:
            name = display_name()
            thumb, photo = prepare_avatar(upload) if upload else (None, None)
        except ValueError as error:
            flash(str(error), "error")
        else:
            with database.connect() as db:
                db.execute("""
                    UPDATE users SET display_name=%s,
                        avatar=CASE WHEN %s THEN NULL ELSE coalesce(%s, avatar) END,
                        avatar_full=CASE WHEN %s THEN NULL ELSE coalesce(%s, avatar_full) END
                    WHERE id=%s AND session_version=%s
                """, (name, "remove_avatar" in request.form, thumb, "remove_avatar" in request.form, photo,
                      g.user["id"], session["version"]))
            flash("Профиль сохранён.", "success")
            return redirect("/profile")
    return render_template("profile.html")


@accounts.get("/avatars/<int:user_id>")
@accounts.get("/avatars/<int:user_id>/full", defaults={"full": True})
def avatar(user_id, full=False):
    with database.connect() as db:
        row = db.execute("""
            SELECT CASE WHEN %s THEN coalesce(avatar_full, avatar) ELSE avatar END AS avatar
            FROM users WHERE id=%s AND (status='active' OR %s)
        """, (full, user_id, g.user["is_admin"])).fetchone()
    if not row or not row["avatar"]:
        abort(404)
    return Response(row["avatar"], mimetype="image/webp")


@accounts.route("/users/<int:user_id>/name", methods=["GET", "POST"])
def rename(user_id):
    if not g.user["is_admin"]:
        abort(403)
    with database.connect() as db:
        employee = db.execute("""
            SELECT id, username, display_name, avatar IS NOT NULL AS has_avatar
            FROM users WHERE id=%s AND NOT is_admin
        """, (user_id,)).fetchone()
        if not employee:
            abort(404)
        if request.method == "POST":
            try:
                name = display_name()
            except ValueError as error:
                flash(str(error), "error")
            else:
                db.execute("UPDATE users SET display_name=%s WHERE id=%s AND NOT is_admin",
                           (name, user_id))
                flash("Имя сотрудника @" + employee["username"] + " обновлено.", "success")
                return redirect("/users")
    return render_template("rename.html", employee=employee)


@accounts.route("/profile/password", methods=["GET", "POST"])
@accounts.route("/users/<int:user_id>/password", methods=["GET", "POST"])
@limiter.limit("10 per minute", methods=["POST"])
def password(user_id=None):
    reset = user_id is not None
    if reset and not g.user["is_admin"]:
        abort(403)
    with database.connect() as db:
        target = db.execute("""
            SELECT id, username, is_admin, password_hash, session_version
            FROM users WHERE id=%s
        """, (user_id if reset else g.user["id"],)).fetchone()
        if not target or (reset and target["is_admin"]):
            abort(404)
        if request.method == "POST":
            new = request.form.get("password", "")
            current = request.form.get("current_password", "")
            check_current = not reset and not g.user["must_change_password"]
            if check_current and not check_password_hash(target["password_hash"], current):
                flash("Неверный текущий пароль.", "error")
            elif error := password_error(new):
                flash(error, "error")
            elif check_password_hash(target["password_hash"], new):
                flash("Новый пароль должен отличаться от текущего.", "error")
            else:
                # После смены пароля старые сессии больше не подходят.
                updated = db.execute("""
                    UPDATE users SET password_hash=%s, must_change_password=%s,
                                     session_version=session_version+1
                    WHERE id=%s AND session_version=%s RETURNING session_version
                """, (generate_password_hash(new), reset, target["id"],
                      target["session_version"] if reset else session["version"])).fetchone()
                if not updated:
                    abort(409, "Данные аккаунта изменились. Обновите страницу.")
                if reset:
                    flash("Временный пароль установлен для " + target["username"] + ".", "success")
                    return redirect("/users")
                session["version"] = updated["session_version"]
                flash("Пароль изменён.", "success")
                return redirect("/profile")
    return render_template("password.html", reset=reset, username=target["username"])


@accounts.get("/users")
def users():
    if not g.user["is_admin"]:
        abort(403)
    with database.connect() as db:
        rows = db.execute("""
            SELECT u.id, u.username, u.display_name, u.avatar IS NOT NULL AS has_avatar,
                   u.status, u.created_at, u.must_change_password,
                   count(a.id) AS actions, max(a.created_at) AS last_action
            FROM users u LEFT JOIN warehouse_activity a ON a.user_id = u.id
            WHERE NOT u.is_admin
            GROUP BY u.id
            ORDER BY (u.status = 'pending') DESC, u.created_at DESC
        """).fetchall()
    address = Path(".tunnel/address.txt")
    link = address.read_text(encoding="utf-8").strip() if address.is_file() else ""
    if not re.fullmatch(r"https://[a-z0-9-]+\.trycloudflare\.com", link):
        link = ""
    return render_template("users.html", rows=rows, link=link)


@accounts.route("/users/<int:user_id>/delete", methods=["GET", "POST"])
def delete_user(user_id):
    if not g.user["is_admin"]:
        abort(403)
    with database.connect() as db:
        query = """
            SELECT id, username, display_name, avatar IS NOT NULL AS has_avatar
            FROM users WHERE id=%s AND NOT is_admin
        """
        if request.method == "POST":
            query += " FOR UPDATE"
        employee = db.execute(query, (user_id,)).fetchone()
        if not employee:
            abort(404)
        if request.method == "POST":
            if request.form.get("confirm", "").strip() != employee["username"]:
                flash("Логин не совпадает. Профиль сохранён.", "error")
            else:
                # Убираем связь с профилем, сохраняя движения и историю товаров.
                db.execute("""
                    UPDATE movements SET user_id=NULL, author_deleted=true WHERE user_id=%s
                """, (user_id,))
                db.execute("UPDATE product_changes SET user_id=NULL WHERE user_id=%s", (user_id,))
                db.execute("DELETE FROM users WHERE id=%s AND NOT is_admin", (user_id,))
                flash("Профиль удалён навсегда. Складские операции сохранены.", "success")
                return redirect("/users")
    return render_template("delete_user.html", employee=employee)


@accounts.get("/users/activity")
def activity():
    if not g.user["is_admin"]:
        abort(403)
    kinds = {"in": "Приход", "out": "Расход", "create": "Создание товара",
             "edit": "Изменение товара", "delete": "Удаление товара", "restore": "Восстановление"}
    filters = {field: request.args.get(field, "").strip()
               for field in ("user_id", "kind", "start", "end", "q")}
    page = max(1, request.args.get("page", 1, type=int))
    with database.connect() as db:
        people = db.execute("SELECT id, username FROM users ORDER BY username").fetchall()
        if filters["user_id"] not in ("", "deleted") and filters["user_id"] not in {str(u["id"]) for u in people}:
            abort(404)
        try:
            start = date.fromisoformat(filters["start"]) if filters["start"] else None
            end = date.fromisoformat(filters["end"]) if filters["end"] else None
            if start and end and start > end:
                raise ValueError
        except ValueError:
            flash("Проверьте даты начала и конца периода.", "error")
            return render_template("activity.html", people=people, kinds=kinds,
                                   filters=filters, page=1, rows=[])
        params = dict(filters, start=start, end=end, pattern=f"%{filters['q']}%",
                      offset=(page - 1) * 30)
        rows = db.execute("""
            SELECT a.*, u.username,
                   count(*) OVER () AS total,
                   sum(greatest(a.quantity, 0)) OVER () AS incoming,
                   sum(greatest(-a.quantity, 0)) OVER () AS outgoing,
                   count(*) FILTER (WHERE a.quantity IS NULL) OVER () AS cards
            FROM warehouse_activity a LEFT JOIN users u ON u.id = a.user_id
            WHERE (%(user_id)s = '' OR coalesce(a.user_id::text, 'deleted') = %(user_id)s)
              AND (%(kind)s = '' OR a.kind = %(kind)s)
              AND (%(start)s::date IS NULL OR a.created_at >= %(start)s::date)
              AND (%(end)s::date IS NULL OR a.created_at < %(end)s::date + 1)
              AND (a.name COLLATE "und-x-icu" ILIKE %(pattern)s OR a.sku ILIKE %(pattern)s
                   OR a.note COLLATE "und-x-icu" ILIKE %(pattern)s
                   OR array_to_string(a.details, ' ') COLLATE "und-x-icu" ILIKE %(pattern)s)
            ORDER BY a.created_at DESC, (a.quantity IS NULL), a.id DESC
            LIMIT 30 OFFSET %(offset)s
        """, params).fetchall()
    return render_template("activity.html", people=people, kinds=kinds,
                           filters=filters, page=page, rows=rows)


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
