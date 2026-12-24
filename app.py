import os
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from flask import Flask, abort, flash, g, redirect, render_template, request, url_for
from waitress import serve

import database
from accounts import PROFILE_REQUEST_LIMIT, SessionCookie, accounts, create_admin, limiter

app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]
if not app.secret_key or app.secret_key == "CHANGE_ME":
    raise RuntimeError("Укажите SECRET_KEY в .env")

app.config.update(SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=32768,
                  PERMANENT_SESSION_LIFETIME=timedelta(hours=12))
app.session_interface = SessionCookie()
limiter.init_app(app)
app.register_blueprint(accounts)


@app.cli.command("init-db")
def init_db():
    with database.connect() as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
        create_admin(db)
    print("Таблицы готовы")


@app.after_request
def headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
    )
    if request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.errorhandler(429)
def rate_limit(error):
    return "Слишком много попыток. Повторите через минуту.", 429


@app.errorhandler(413)
def too_large(error):
    if request.endpoint == "accounts.profile":
        flash("Выберите изображение размером до 5 МБ.", "error")
        return redirect("/profile")
    return "Слишком большой объём данных.", 413


@app.template_filter("money")
def money(value):
    return f"{value:,.2f}".removesuffix(".00").replace(",", " ").replace(".", ",") + " ₽"


# Общий запрос для журнала и последних операций на главной.
history_sql = """
    SELECT event.*, p.sku, COALESCE(event.product_name, p.name) AS name, u.username,
           u.status='active' AS active, u.display_name, u.avatar IS NOT NULL AS has_avatar
    FROM (
        SELECT id, created_at, product_id, product_name, user_id, quantity, note,
               CASE WHEN quantity > 0 THEN 'in' ELSE 'out' END AS kind, author_deleted
        FROM movements
        UNION ALL
        SELECT id, created_at, product_id, product_name, user_id, NULL, details[1], kind,
               user_id IS NULL AS author_deleted
        FROM product_changes WHERE kind IN ('delete', 'restore')
    ) AS event
    JOIN products p ON p.id = event.product_id
    LEFT JOIN users u ON u.id = event.user_id
"""
history_order = " ORDER BY event.created_at DESC, event.id DESC, event.kind"


@app.get("/")
def overview():
    days = 30 if request.args.get("days") == "30" else 7
    with database.connect() as db:
        stats = db.execute("""
            SELECT count(*) AS total, coalesce(sum(balance),0) AS units,
                   coalesce(sum(price * balance),0) AS value,
                   count(*) FILTER (WHERE balance <= minimum) AS low
            FROM stock
        """).fetchone()
        low = db.execute("""
            SELECT * FROM stock WHERE balance <= minimum ORDER BY balance, name LIMIT 4
        """).fetchall()
        recent = db.execute(history_sql + history_order + " LIMIT 5").fetchall()
        daily = db.execute("""
            SELECT created_at::date AS day,
                   sum(greatest(quantity, 0)) AS incoming,
                   sum(greatest(-quantity, 0)) AS outgoing
            FROM movements WHERE created_at >= current_date - %s
            GROUP BY day
        """, (days - 1,)).fetchall()
        today = db.execute("SELECT current_date AS day").fetchone()["day"]
    by_day = {row["day"]: row for row in daily}
    chart = []
    for i in reversed(range(days)):
        day = today - timedelta(days=i)
        row = by_day.get(day, {})
        chart.append([day.strftime("%d.%m"), row.get("incoming", 0), row.get("outgoing", 0)])
    return render_template("overview.html", stats=stats, low=low, rows=recent,
                           chart=chart, days=days, today=today)


@app.get("/employees")
def employees():
    q = request.args.get("q", "").strip()
    with database.connect() as db:
        rows = db.execute("""
            SELECT id, username, display_name, is_admin, avatar IS NOT NULL AS has_avatar
            FROM users WHERE status='active'
              AND (username COLLATE "und-x-icu" ILIKE %(query)s
                   OR display_name COLLATE "und-x-icu" ILIKE %(query)s)
            ORDER BY coalesce(display_name, username) COLLATE "und-x-icu", id
        """, {"query": f"%{q}%"}).fetchall()
    return render_template("employees.html", rows=rows, q=q)


@app.get("/employees/<int:user_id>")
def employee(user_id):
    with database.connect() as db:
        person = db.execute("""
            SELECT id, username, display_name, is_admin, created_at, avatar IS NOT NULL AS has_avatar
            FROM users WHERE id=%s AND status='active'
        """, (user_id,)).fetchone()
        if not person:
            abort(404)
        # Здесь видны только те операции, которые и так доступны на складе.
        rows = db.execute(history_sql + " WHERE event.user_id=%s" + history_order + " LIMIT 5",
                          (user_id,)).fetchall()
    return render_template("employee.html", person=person, rows=rows)


@app.get("/products")
def products():
    trash = request.args.get("trash") == "1"
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "")
    low = not trash and request.args.get("low") == "1"
    with database.connect() as db:
        rows = db.execute("""
            SELECT * FROM all_stock WHERE (archived_at IS NOT NULL) = %s
            AND (name COLLATE "und-x-icu" ILIKE %s OR sku COLLATE "und-x-icu" ILIKE %s)
            AND (%s = '' OR category = %s) AND (NOT %s OR balance <= minimum)
            ORDER BY archived_at DESC, name
        """, (trash, f"%{q}%", f"%{q}%", category, category, low)).fetchall()
        categories = db.execute("""
            SELECT DISTINCT category FROM products
            WHERE (archived_at IS NOT NULL) = %s ORDER BY category
        """, (trash,)).fetchall()
    return render_template("products.html", rows=rows, categories=categories,
                           q=q, category=category, low=low, trash=trash)


@app.route("/product/<int:product_id>/<any(delete,restore):action>", methods=["GET", "POST"])
def product_status(product_id, action):
    deleting = action == "delete"
    back = "/products" if deleting else "/products?trash=1"
    with database.connect() as db:
        if request.method == "POST":
            db.execute("SELECT id FROM products WHERE id=%s FOR UPDATE", (product_id,))
        item = db.execute("SELECT * FROM all_stock WHERE id=%s", (product_id,)).fetchone()
        if not item:
            abort(404)
        if (item["archived_at"] is None) != deleting:
            flash("Статус товара уже изменён.", "error")
            return redirect(back)
        if request.method == "POST":
            if request.form.get("balance", type=int) != item["balance"]:
                flash("Остаток изменился. Проверьте количество и подтвердите ещё раз.", "error")
            else:
                db.execute("""
                    UPDATE products SET archived_at = CASE WHEN %s THEN now() END WHERE id=%s
                """, (deleting, product_id))
                db.execute("""
                    INSERT INTO product_changes (user_id, product_id, product_name, kind, details)
                    VALUES (%s, %s, %s, %s, %s)
                """, (g.user["id"], product_id, item["name"], action,
                      [f"Остаток: {item['balance']} шт."]))
                status = "перемещён в корзину" if deleting else "восстановлен"
                flash(f"Товар «{item['name']}» {status}.", "success")
                return redirect(back)
    return render_template("product_status.html", item=item, deleting=deleting, back=back, trash=not deleting)


def product_values(form):
    name = form.get("name", "").strip()
    category = form.get("category", "").strip()
    if not (0 < len(name) <= 100 and 0 < len(category) <= 50):
        raise ValueError("Укажите название и категорию товара.")
    try:
        price = Decimal(form.get("price", "").replace(",", "."))
        minimum = int(form.get("minimum", 5))
        if not (price.is_finite() and 0 <= price < 10**10 and
                price == round(price, 2) and 0 <= minimum <= 10**9):
            raise ValueError
    except (ValueError, InvalidOperation):
        raise ValueError("Проверьте цену и минимальный остаток.") from None
    return name, category, price, minimum


def log_product(db, product, previous=None):
    fields = {"name": "Название", "category": "Категория", "price": "Цена", "minimum": "Минимум"}
    details = []
    for key, label in fields.items():
        if previous and previous[key] == product[key]:
            continue
        if not previous and key == "name":
            continue
        format_value = money if key == "price" else str
        value = format_value(product[key])
        if previous:
            value = f"{format_value(previous[key])} → {value}"
        details.append(f"{label}: {value}")
    if details:
        db.execute("""
            INSERT INTO product_changes (user_id, product_id, product_name, kind, details)
            VALUES (%s, %s, %s, %s, %s)
        """, (g.user["id"], product["id"], product["name"],
              "edit" if previous else "create", details))


def create_product(db, values):
    product = db.execute("""
        INSERT INTO products (name, category, price, minimum)
        VALUES (%s, %s, %s, %s) RETURNING *
    """, values).fetchone()
    log_product(db, product)
    return product


@app.route("/product", methods=["GET", "POST"])
@app.route("/product/<int:product_id>", methods=["GET", "POST"])
def product(product_id=None):
    with database.connect() as db:
        item = {}
        sku = None
        if product_id is not None:
            query = "SELECT * FROM products WHERE id=%s AND archived_at IS NULL"
            if request.method == "POST":
                query += " FOR UPDATE"
            item = db.execute(query, (product_id,)).fetchone()
            if not item:
                abort(404)
            sku = item["sku"]
        if request.method == "POST":
            previous = item
            item = request.form
            try:
                values = product_values(item)
                if product_id is None:
                    initial = int(item.get("initial", 0))
                    if not 0 <= initial <= 10**9:
                        raise ValueError
                    row = create_product(db, values)
                    sku = row["sku"]
                    if initial:
                        add_movement(db, row["id"], "in", initial, "Начальный остаток", g.user["id"])
                else:
                    updated = db.execute("""
                        UPDATE products SET name=%s, category=%s, price=%s, minimum=%s WHERE id=%s
                        RETURNING *
                    """, values + (product_id,)).fetchone()
                    log_product(db, updated, previous)
                flash(f"Товар сохранён. Артикул {sku}", "success")
                return redirect(url_for("products"))
            except ValueError:
                flash("Проверьте название, категорию, цену и количество.", "error")
    return render_template("product.html", item=item, sku=sku)


@app.get("/history")
def history():
    q = request.args.get("q", "").strip()
    kind = request.args.get("kind", "")
    with database.connect() as db:
        rows = db.execute(history_sql + """
            WHERE (COALESCE(event.product_name, p.name) COLLATE "und-x-icu" ILIKE %(q)s
                   OR p.sku ILIKE %(q)s OR event.note COLLATE "und-x-icu" ILIKE %(q)s)
              AND (%(kind)s = '' OR event.kind = %(kind)s)
        """ + history_order, {"q": f"%{q}%", "kind": kind}).fetchall()
    return render_template("history.html", rows=rows, q=q, kind=kind)


def add_movement(db, product_id, kind, quantity, note, user_id):
    if kind not in ("in", "out") or not 1 <= quantity <= 10**9 or len(note) > 200:
        raise ValueError("Проверь тип операции, количество и комментарий.")
    # Блокировка строки товара до конца операции исключает двойное списание.
    product = db.execute("""
        SELECT name FROM products WHERE id=%s AND archived_at IS NULL FOR UPDATE
    """, (product_id,)).fetchone()
    if not product:
        raise ValueError("Товар недоступен. Выберите товар из каталога.")
    balance = db.execute("SELECT balance FROM stock WHERE id=%s", (product_id,)).fetchone()["balance"]
    if kind == "out":
        if quantity > balance:
            raise ValueError(f"Недостаточно товара. На складе {balance} шт.")
        quantity = -quantity
    db.execute("""
        INSERT INTO movements (product_id, quantity, note, user_id, product_name, balance_before)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (product_id, quantity, note, user_id, product["name"], balance))


@app.route("/movement", methods=["GET", "POST"])
def movement():
    data = request.form if request.method == "POST" else request.args
    selected = data.get("product_id", type=int)
    custom = data.get("source") == "new"
    if request.method == "POST":
        try:
            quantity = request.form.get("quantity", 0, type=int)
            kind = request.form.get("kind")
            message = "Операция проведена"
            with database.connect() as db:
                if custom:
                    if kind != "in":
                        raise ValueError("Для нового товара сначала оформите приход.")
                    # Карточка и первый приход сохраняются одной транзакцией.
                    product = create_product(db, product_values(request.form))
                    selected = product["id"]
                    message = f"Товар добавлен. Артикул {product['sku']}. Приход проведён."
                add_movement(db, selected, kind, quantity,
                             request.form.get("note", "").strip(), g.user["id"])
            flash(message, "success")
            return redirect(url_for("history"))
        except ValueError as error:
            flash(str(error), "error")
    with database.connect() as db:
        items = db.execute("SELECT * FROM stock ORDER BY name").fetchall()
    return render_template("movement.html", items=items, selected=selected, custom=custom or not items)


if __name__ == "__main__":
    serve(app, host="127.0.0.1", port=5050, max_request_body_size=PROFILE_REQUEST_LIMIT)
