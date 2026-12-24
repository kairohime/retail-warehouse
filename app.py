import os
import secrets
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from psycopg.rows import dict_row

load_dotenv()
app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
if any(value in ("", "CHANGE_ME") for value in (app.secret_key, os.environ["ADMIN_PASSWORD"])):
    raise RuntimeError("Укажи свои SECRET_KEY и ADMIN_PASSWORD в .env")


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row,
                           options="-c timezone=Asia/Krasnoyarsk")


@app.cli.command("init-db")
def init_db():
    with connect() as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
    print("Таблицы готовы")


@app.before_request
def check_access():
    if request.endpoint == "static":
        return
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(24)
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400, "Обнови страницу и попробуй ещё раз.")
    if not session.get("logged_in") and request.endpoint != "login":
        return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        password = request.form.get("password", "")
        if secrets.compare_digest(password.encode(), os.environ["ADMIN_PASSWORD"].encode()):
            session.clear()
            session["logged_in"] = True
            return redirect(url_for("overview"))
        flash("Неверный пароль", "error")
    return render_template("login.html")


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.template_filter("money")
def money(value):
    return f"{value:,.2f}".removesuffix(".00").replace(",", " ").replace(".", ",") + " ₽"


# Общий запрос для журнала и последних операций на главной.
history_sql = """
    SELECT m.*, p.name, p.sku, p.category
    FROM movements m JOIN products p ON m.product_id = p.id
"""


@app.get("/")
def overview():
    days = 30 if request.args.get("days") == "30" else 7
    with connect() as db:
        stats = db.execute("""
            SELECT count(*) AS total, coalesce(sum(balance),0) AS units,
                   coalesce(sum(price * balance),0) AS value,
                   count(*) FILTER (WHERE balance <= minimum) AS low
            FROM stock
        """).fetchone()
        low = db.execute("""
            SELECT * FROM stock WHERE balance <= minimum ORDER BY balance, name LIMIT 4
        """).fetchall()
        recent = db.execute(history_sql + " ORDER BY m.id DESC LIMIT 5").fetchall()
        daily = db.execute("""
            SELECT created_at::date AS day,
                   sum(greatest(quantity, 0)) AS incoming,
                   sum(greatest(-quantity, 0)) AS outgoing
            FROM movements WHERE created_at >= current_date - %s
            GROUP BY day
        """, (days - 1,)).fetchall()
        today = db.execute("SELECT current_date AS day").fetchone()["day"]
    # Добавляю пустые дни, чтобы на графике не было пропусков.
    by_day = {row["day"]: row for row in daily}
    chart = []
    for i in reversed(range(days)):
        day = today - timedelta(days=i)
        row = by_day.get(day, {})
        chart.append([day.strftime("%d.%m"), row.get("incoming", 0), row.get("outgoing", 0)])
    return render_template("overview.html", stats=stats, low=low, rows=recent,
                           chart=chart, days=days)


@app.get("/products")
def products():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "")
    low = request.args.get("low") == "1"
    with connect() as db:
        rows = db.execute("""
            SELECT * FROM stock WHERE (name COLLATE "und-x-icu" ILIKE %s OR sku COLLATE "und-x-icu" ILIKE %s)
            AND (%s = '' OR category = %s) AND (NOT %s OR balance <= minimum)
            ORDER BY name
        """, (f"%{q}%", f"%{q}%", category, category, low)).fetchall()
        categories = db.execute("SELECT DISTINCT category FROM products ORDER BY category").fetchall()
    return render_template("products.html", rows=rows, categories=categories,
                           q=q, category=category, low=low)


@app.route("/product", methods=["GET", "POST"])
@app.route("/product/<int:product_id>", methods=["GET", "POST"])
def product(product_id=None):
    with connect() as db:
        item = {}
        if product_id is not None:
            item = db.execute("SELECT * FROM products WHERE id=%s", (product_id,)).fetchone()
            if not item:
                abort(404)
        if request.method == "POST":
            item = request.form
            try:
                sku = item["sku"].strip().upper()
                name = item["name"].strip()
                category = item["category"].strip()
                price = Decimal(item["price"].replace(",", "."))
                minimum = int(item["minimum"])
                if not (0 < len(sku) <= 30 and 0 < len(name) <= 100 and 0 < len(category) <= 50):
                    raise ValueError
                if not (price.is_finite() and 0 <= price < 10**10 and
                        price == round(price, 2) and 0 <= minimum <= 10**9):
                    raise ValueError
                values = (sku, name, category, price, minimum)
                if product_id is None:
                    db.execute("""
                        INSERT INTO products (sku, name, category, price, minimum)
                        VALUES (%s, %s, %s, %s, %s)
                    """, values)
                else:
                    db.execute("""
                        UPDATE products SET sku=%s, name=%s, category=%s, price=%s,
                        minimum=%s WHERE id=%s
                    """, values + (product_id,))
                flash("Товар сохранён", "success")
                return redirect(url_for("products"))
            except psycopg.errors.UniqueViolation:
                flash("Товар с таким артикулом уже есть", "error")
            except (ValueError, InvalidOperation):
                flash("Проверь поля. Цена и минимум должны быть неотрицательными.", "error")
    return render_template("product.html", item=item, editing=product_id is not None)


@app.get("/history")
def history():
    q = request.args.get("q", "").strip()
    kind = request.args.get("kind", "")
    with connect() as db:
        rows = db.execute(history_sql + """
            WHERE (p.name COLLATE "und-x-icu" ILIKE %s OR p.sku COLLATE "und-x-icu" ILIKE %s OR m.note COLLATE "und-x-icu" ILIKE %s)
            AND (%s = '' OR (%s = 'in' AND quantity > 0) OR (%s = 'out' AND quantity < 0))
            ORDER BY m.id DESC
        """, (f"%{q}%", f"%{q}%", f"%{q}%", kind, kind, kind)).fetchall()
    return render_template("history.html", rows=rows, q=q, kind=kind)


def add_movement(db, product_id, kind, quantity, note):
    if kind not in ("in", "out") or not 1 <= quantity <= 10**9 or len(note) > 200:
        raise ValueError("Проверь тип операции, количество и комментарий.")
    # Пока я проверяю остаток, другая операция с этим товаром подождёт.
    product = db.execute("SELECT id FROM products WHERE id=%s FOR UPDATE", (product_id,)).fetchone()
    if not product:
        raise ValueError("Выбери товар из списка.")
    if kind == "out":
        row = db.execute("SELECT balance FROM stock WHERE id=%s", (product_id,)).fetchone()
        if quantity > row["balance"]:
            raise ValueError(f"Недостаточно товара. На складе {row['balance']} шт.")
        quantity = -quantity
    db.execute("INSERT INTO movements (product_id, quantity, note) VALUES (%s, %s, %s)",
               (product_id, quantity, note))


@app.route("/movement", methods=["GET", "POST"])
def movement():
    data = request.form if request.method == "POST" else request.args
    selected = data.get("product_id", type=int)
    if request.method == "POST":
        try:
            quantity = request.form.get("quantity", 0, type=int)
            with connect() as db:
                add_movement(db, selected, request.form.get("kind"), quantity,
                             request.form.get("note", "").strip())
            flash("Операция проведена", "success")
            return redirect(url_for("history"))
        except ValueError as error:
            flash(str(error), "error")
    with connect() as db:
        items = db.execute("SELECT * FROM stock ORDER BY name").fetchall()
    return render_template("movement.html", items=items, selected=selected)


if __name__ == "__main__":
    app.run(port=5050)
