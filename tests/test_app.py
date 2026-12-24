"""Каждый тест работает в отдельной схеме PostgreSQL."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

import app
import database


class WarehouseTests(unittest.TestCase):
    def setUp(self):
        self.schema = "test_" + uuid4().hex
        with database.connect() as db:
            db.execute("CREATE SCHEMA " + self.schema)
        self.addCleanup(self.drop_schema)
        original_connect = database.connect

        def test_connection():
            db = original_connect()
            db.execute("SET search_path TO " + self.schema)
            return db

        mock = patch("database.connect", test_connection)
        mock.start()
        self.addCleanup(mock.stop)
        with database.connect() as db:
            db.execute(Path("schema.sql").read_text(encoding="utf-8"))

            app.create_admin(db)

        app.limiter.reset()
        self.client = app.app.test_client()
        self.assertEqual(self.client.get("/").status_code, 302)
        self.client.get("/login")
        self.post("/login", username="admin", password=os.environ["ADMIN_PASSWORD"])
        self.product = dict(name="Мышь", category="Офис", price="12.50", minimum=2)
        self.post("/product", **self.product)

    def drop_schema(self):
        with database.connect() as db:
            db.execute("DROP SCHEMA " + self.schema + " CASCADE")

    def post(self, url, **data):
        with self.client.session_transaction() as session:
            data["csrf"] = session["csrf"]
        with self.client.post(url, data=data, follow_redirects=True) as response:
            self.assertEqual(response.status_code, 200)
            return response.get_data(as_text=True)

    def balance(self):
        with database.connect() as db:
            return db.execute("SELECT balance FROM stock WHERE id=1").fetchone()["balance"]

    def login_employee(self):
        admin = self.client
        self.client = app.app.test_client()
        self.client.get("/register")
        self.post("/register", username="worker", password="Warehouse-123", confirm="Warehouse-123")
        with admin.session_transaction() as session:
            data = {"csrf": session["csrf"], "status": "active"}
        self.assertEqual(admin.post("/users/2", data=data).status_code, 302)
        self.assertIn("Обзор склада", self.post("/login", username="worker", password="Warehouse-123"))
        return admin

    def test_profile(self):
        admin = self.login_employee()
        photo = BytesIO()
        Image.new("RGB", (380, 250), "purple").save(photo, "PNG")
        photo.seek(0)
        result = self.post("/profile", display_name="  Анна  ", avatar=(photo, "photo.png"),
                           user_id=1, username="admin", is_admin="1")
        self.assertIn("Профиль сохранён", result)
        self.assertIn("Анна", self.client.get("/").get_data(as_text=True))
        users = admin.get("/users").get_data(as_text=True)
        self.assertIn("Анна", users)
        self.assertIn("Логин worker", users)
        self.assertEqual(self.client.get("/users").status_code, 403)
        self.assertEqual(self.client.get("/avatars/1").status_code, 404)
        self.assertEqual(admin.get("/avatars/1").status_code, 404)
        response = self.client.get("/avatars/2")
        self.assertEqual(response.mimetype, "image/webp")
        self.assertEqual(Image.open(BytesIO(response.data)).size, (192, 192))
        full = self.client.get("/avatars/2/full")
        self.assertEqual(Image.open(BytesIO(full.data)).size, (380, 250))
        self.assertEqual(response.data, admin.get("/avatars/2").data)
        self.post("/profile", display_name="Анна Петрова")
        self.assertEqual(response.data, self.client.get("/avatars/2").data)
        self.assertEqual(full.data, self.client.get("/avatars/2/full").data)
        self.post("/profile", display_name="", remove_avatar="on")
        self.assertEqual(admin.get("/avatars/2").status_code, 404)
        self.assertEqual(admin.get("/avatars/2/full").status_code, 404)
        self.assertNotIn("Анна", self.client.get("/").get_data(as_text=True))

    def test_employee_directory(self):
        admin = self.login_employee()
        with database.connect() as db:
            db.execute("""
                INSERT INTO users (username, password_hash, status, display_name, avatar)
                VALUES ('anna', 'unused', 'active', 'Анна Орлова', %s),
                       ('pending_user', 'unused', 'pending', NULL, NULL),
                       ('blocked_user', 'unused', 'blocked', NULL, %s)
            """, (b"old-photo", b"hidden"))
        for path in ("/employees", "/employees/3", "/avatars/3", "/avatars/3/full"):
            self.assertEqual(app.app.test_client().get(path).location, "/login")
        directory = self.client.get("/employees").get_data(as_text=True)
        self.assertIn("Анна Орлова", directory)
        self.assertNotIn("pending_user", directory)
        self.assertNotIn("blocked_user", directory)
        for q in ["оРлоВА", "ANN"]:
            results = self.client.get("/employees", query_string={"q": q}).get_data(as_text=True)
            self.assertIn('href="/employees/3"', results)
            self.assertNotIn('href="/employees/1"', results)
        self.assertEqual(self.client.get("/employees/4").status_code, 404)
        self.assertEqual(self.client.get("/employees/5").status_code, 404)
        self.assertEqual(self.client.get("/avatars/5/full").status_code, 404)
        self.assertEqual(self.client.get("/avatars/5").status_code, 404)
        self.assertEqual(self.client.get("/avatars/3/full").data, b"old-photo")
        profile = self.client.get("/employees/3").get_data(as_text=True)
        self.assertIn('href="/avatars/3/full"', profile)
        self.assertNotIn("/users/activity", profile)
        self.assertNotIn("/users/3/name", profile)
        self.assertIn("/users/3/name", admin.get("/employees/3").get_data(as_text=True))

    def test_employee_rename(self):
        admin = self.login_employee()
        employee = self.client
        self.post("/movement", kind="in", product_id=1, quantity=7, note="Вторая поставка")
        with employee.session_transaction() as session:
            data = {"csrf": session["csrf"], "display_name": "Иван"}
        self.assertEqual(employee.post("/users/1/name", data=data).status_code, 403)
        self.assertEqual(employee.get("/users/2/name").status_code, 403)
        self.assertEqual(admin.get("/users/1/name").status_code, 404)
        self.assertEqual(admin.post("/users/2/name", data={}).status_code, 400)
        self.client = admin
        self.assertIn("до 60", self.post("/users/2/name", display_name="И" * 61))
        self.post("/users/2/name", display_name="  Иван Соловьёв  ", username="other", is_admin="1")
        for path in ("/employees", "/employees/2", "/history", "/", "/profile"):
            result = employee.get(path).get_data(as_text=True)
            self.assertIn("Иван Соловьёв", result)
            self.assertIn("worker", result)
        self.assertEqual(employee.get("/users").status_code, 403)
        self.assertIn("Вторая поставка", admin.get("/employees/2").get_data(as_text=True))
        self.assertNotIn("Вторая поставка", employee.get("/employees/1").get_data(as_text=True))
        self.post("/users/2/name", display_name="")
        self.assertNotIn("Иван Соловьёв", employee.get("/employees").get_data(as_text=True))

    def test_delete_user_permissions(self):
        admin = self.login_employee()
        employee = self.client
        path = "/users/2/delete"
        with employee.session_transaction() as session:
            data = {"csrf": session["csrf"], "confirm": "worker"}
        self.assertEqual(employee.get(path).status_code, 403)
        self.assertEqual(employee.post(path, data=data).status_code, 403)
        self.assertEqual(admin.post(path, data={"confirm": "worker"}).status_code, 400)
        with admin.session_transaction() as session:
            data = {"csrf": session["csrf"], "confirm": "admin"}
        self.assertEqual(admin.get("/users/1/delete").status_code, 404)
        self.assertEqual(admin.post("/users/1/delete", data=data).status_code, 404)
        self.assertIn(path, admin.get("/users").get_data(as_text=True))
        self.assertIn(path, admin.get("/employees/2").get_data(as_text=True))
        self.assertNotIn(path, employee.get("/employees/2").get_data(as_text=True))
        self.assertIn("Удалить навсегда", admin.get(path).get_data(as_text=True))
        self.client = admin
        for login in ("", "admin", "worker2"):
            self.assertIn("Логин не совпадает", self.post(path, confirm=login))
        self.assertEqual(employee.get("/profile").status_code, 200)

    def test_delete_user_preserves_history(self):
        admin = self.login_employee()
        employee = self.client
        photo = BytesIO()
        Image.new("RGB", (380, 250)).save(photo, "PNG")
        photo.seek(0)
        self.post("/profile", display_name="Андрей", avatar=(photo, "photo.png"))
        self.post("/movement", kind="in", product_id=1, quantity=8, note="Партия 11")
        self.post("/movement", kind="out", product_id=1, quantity=3)
        self.post("/product/1", **dict(self.product, price="22"))
        self.post("/product/1/delete", balance=5)
        self.post("/product/1/restore", balance=5)
        self.client = admin
        self.assertIn("Профиль удалён навсегда", self.post("/users/2/delete", confirm="worker"))
        self.assertEqual(self.balance(), 5)
        self.assertEqual(employee.get("/products").location, "/login")
        for path in ("/employees/2", "/avatars/2", "/avatars/2/full", "/users/2/delete"):
            self.assertEqual(admin.get(path).status_code, 404)
        with database.connect() as db:
            self.assertIsNone(db.execute("SELECT id FROM users WHERE id=2").fetchone())
            self.assertEqual(db.execute("SELECT count(*) AS n FROM movements WHERE author_deleted").fetchone()["n"], 2)
        for path in ("/", "/history", "/users/activity", "/users/activity?user_id=deleted"):
            page = admin.get(path).get_data(as_text=True)
            self.assertIn("Удалённый сотрудник", page)
            self.assertIn("Партия 11", page)
            self.assertNotIn("worker", page)
            self.assertNotIn("Андрей", page)
            self.assertNotIn("/employees/2", page)
        filtered = admin.get("/users/activity?user_id=deleted").get_data(as_text=True)
        self.assertEqual(filtered.count('<article class="event">'), 5)
        self.assertIn("Цена: 12,50 ₽ → 22 ₽", filtered)
        self.client = employee
        login = dict(username="worker", password="Warehouse-123")
        self.assertIn("Неверный логин", self.post("/login", **login))
        self.assertIn("Заявка отправлена", self.post("/register", **login, confirm=login["password"]))
        self.assertIn("ожидает", self.post("/login", **login))
        self.client = admin
        self.post("/users/3", status="active")
        self.assertNotIn("Партия 11", admin.get("/employees/3").get_data(as_text=True))
        self.assertNotIn("Партия 11", admin.get("/users/activity?user_id=3").get_data(as_text=True))

    def test_delete_pending_and_blocked_users(self):
        with database.connect() as db:
            db.execute("""
                INSERT INTO users (username, password_hash, status)
                VALUES ('waiting', 'unused', 'pending'), ('closed', 'unused', 'blocked')
            """)
        self.post("/users/2/delete", confirm="waiting")
        self.post("/users/3/delete", confirm="closed")
        with database.connect() as db:
            self.assertEqual(db.execute("SELECT username FROM users").fetchall(), [{"username": "admin"}])

    def test_profile_validation(self):
        self.assertEqual(self.client.post("/profile", data={"display_name": "Аня"}).status_code, 400)
        self.assertIn("до 60", self.post("/profile", display_name="А" * 61))
        for data, error in [(b"<svg/>", "Не удалось открыть"), (bytes(5 * 1024 * 1024 + 1), "до 5 МБ")]:
            result = self.post("/profile", display_name="Аня", avatar=(BytesIO(data), "test.jpg"))
            self.assertIn(error, result)
        self.assertNotIn("Аня", self.client.get("/").get_data(as_text=True))
        self.assertEqual(self.client.get("/avatars/1").status_code, 404)

    def test_reset_password(self):
        admin = self.login_employee()
        employee = self.client
        temp = "Temporary-456"
        with employee.session_transaction() as session:
            data = {"csrf": session["csrf"], "password": temp, "confirm": temp}
        self.assertEqual(employee.post("/users/1/password", data=data).status_code, 403)
        self.assertEqual(employee.get("/users/2/password").status_code, 403)
        self.assertEqual(admin.get("/users/1/password").status_code, 404)
        self.client = admin
        self.assertIn("не совпадают", self.post("/users/2/password", password=temp, confirm="typo"))
        self.assertEqual(employee.get("/").status_code, 200)
        result = self.post("/users/2/password", password=temp, confirm=temp)
        self.assertIn("Временный пароль установлен", result)
        self.assertNotIn(temp, result)
        self.assertEqual(employee.get("/products").location, "/login")
        self.client = employee
        self.assertIn("Неверный", self.post("/login", username="worker", password="Warehouse-123"))
        self.assertIn("с временным паролем", self.post("/login", username="worker", password=temp))
        self.assertEqual(employee.get("/").location, "/profile/password")
        self.post("/movement", kind="in", product_id=1, quantity=5)
        self.assertEqual(self.balance(), 0)
        self.assertIn("отличаться", self.post("/profile/password", password=temp, confirm=temp))
        new = "Employee-789"
        self.assertIn("Пароль изменён", self.post("/profile/password", password=new, confirm=new))
        self.assertEqual(employee.get("/products").status_code, 200)
        self.post("/logout")
        self.assertIn("Неверный", self.post("/login", username="worker", password=temp))
        self.assertIn("Обзор склада", self.post("/login", username="worker", password=new))

    def test_own_password(self):
        path = "/profile/password"
        data = {"password": "New-Password-123", "confirm": "New-Password-123"}
        self.assertIn("Неверный текущий", self.post(path, current_password="wrong", **data))
        self.assertIn("Пароль изменён", self.post(path, current_password=os.environ["ADMIN_PASSWORD"], **data))
        self.assertEqual(self.client.get("/users").status_code, 200)
        self.post("/logout")
        self.assertIn("Неверный", self.post("/login", username="admin", password=os.environ["ADMIN_PASSWORD"]))
        self.assertIn("Обзор склада", self.post("/login", username="admin", password=data["password"]))

    def test_reset_keeps_blocked_account_closed(self):
        admin = self.login_employee()
        employee = self.client
        self.client = admin
        self.post("/users/2", status="blocked")
        temp = "Temporary-456"
        self.post("/users/2/password", password=temp, confirm=temp)
        self.client = employee
        self.assertIn("Доступ закрыт", self.post("/login", username="worker", password=temp))
        self.assertEqual(self.client.get("/products").location, "/login")

    def test_income_expense(self):
        self.assertEqual(self.balance(), 0)
        self.post("/movement", product_id=1, kind="in", quantity=10)
        self.post("/movement", product_id=1, kind="out", quantity=8)
        self.assertEqual(self.balance(), 2)
        self.assertIn("Мышь", self.client.get("/products?low=1").get_data(as_text=True))
        self.assertIn("Недостаточно", self.post("/movement", product_id=1, kind="out", quantity=3))
        self.post("/movement", product_id=1, kind="out", quantity=-1)
        self.assertEqual(self.balance(), 2)

    def test_catalog(self):
        self.assertIn("100002", self.post("/product", **self.product, sku="100001"))
        self.assertIn("Мышь", self.client.get("/products?q=мышь").get_data(as_text=True))
        self.post("/product/1", **dict(self.product, sku="NEW", name="Мышь USB"))
        with database.connect() as db:
            self.assertEqual(db.execute("SELECT sku FROM products WHERE id=1").fetchone()["sku"], "100001")
        self.assertIn("Мышь USB", self.client.get("/products").get_data(as_text=True))
        self.assertEqual(self.client.post("/movement").status_code, 400)

    def test_change_selection(self):
        self.post("/product", **dict(self.product, name="Коврик"))
        self.post("/movement?product_id=2", product_id=1, kind="in", quantity=3)
        self.assertEqual(self.balance(), 3)

    def test_parallel_expenses(self):
        self.post("/movement", product_id=1, kind="in", quantity=5)

        def sell():
            try:
                with database.connect() as db:
                    app.add_movement(db, 1, "out", 4, "Продажа", 1)
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(sell), pool.submit(sell)]
            self.assertEqual(sum(task.result() for task in attempts), 1)
        self.assertEqual(self.balance(), 1)

    def test_initial_stock(self):
        self.post("/product", **self.product, initial=17)
        with database.connect() as db:
            row = db.execute("SELECT balance FROM stock WHERE id=2").fetchone()
            self.assertEqual(row["balance"], 17)
            row = db.execute("SELECT user_id FROM movements WHERE product_id=2").fetchone()
            self.assertEqual(row["user_id"], 1)

    def test_create_during_receipt(self):
        response = self.post("/movement", source="new", kind="in", product_id=1,
                             name="Термокружка", category="Посуда", price="350,50",
                             minimum=3, quantity=12, note="Первая поставка")
        self.assertIn("Термокружка", response)
        self.assertIn("Первая поставка", response)
        self.assertEqual(self.balance(), 0)
        with database.connect() as db:
            item = db.execute("SELECT * FROM stock WHERE sku='100002'").fetchone()
            self.assertEqual(item["balance"], 12)
            self.assertEqual(item["category"], "Посуда")
            self.assertEqual(str(item["price"]), "350.50")
            self.assertEqual(db.execute("SELECT count(*) AS n FROM movements").fetchone()["n"], 1)

    def test_failed_receipt_leaves_no_product(self):
        for kind, quantity in [("out", 1), ("in", 0), ("in", -2)]:
            self.post("/movement", source="new", kind=kind, quantity=quantity, **self.product)
        with database.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM products").fetchone()["n"], 1)

    def test_registration_access(self):
        admin = self.client
        self.client = app.app.test_client()
        self.client.get("/register")
        login = dict(username="Store_1", password="Warehouse-123")
        result = self.post("/register", **login, confirm=login["password"], is_admin=True)
        self.assertIn("Заявка отправлена", result)
        self.assertIn("уже занят", self.post("/register", **login, confirm=login["password"]))
        self.assertIn("ожидает", self.post("/login", **login))
        self.assertEqual(self.client.get("/history").status_code, 302)
        employee = self.client
        self.client = admin
        self.post("/users/2", status="active")
        self.client = employee
        self.assertIn("Обзор склада", self.post("/login", **login))
        self.assertEqual(employee.get("/users").status_code, 403)
        self.assertEqual(employee.get("/users/activity?user_id=1").status_code, 403)
        with employee.session_transaction() as session:
            token = session["csrf"]
        self.assertIn("/product/1/delete", employee.get("/products").get_data(as_text=True))
        self.assertIn("/products?trash=1", employee.get("/").get_data(as_text=True))
        for action in ("delete", "restore"):
            path = f"/product/1/{action}"
            self.assertEqual(employee.get(path).status_code, 200)
            self.post(path, balance=0)
            log = admin.get(f"/users/activity?user_id=2&kind={action}").get_data(as_text=True)
            self.assertIn("Артикул 100001", log)
            if action == "delete":
                for client in (admin, employee):
                    self.assertIn("/product/1/restore", client.get("/products?trash=1").get_data(as_text=True))
        self.assertEqual(self.balance(), 0)
        self.assertEqual(employee.post("/users/1", data={"status":"blocked", "csrf":token}).status_code, 403)
        self.assertIn("store_1", self.post("/movement", product_id=1, kind="in", quantity=4))
        self.client = admin
        self.post("/users/2", status="blocked")
        self.assertEqual(employee.get("/products?trash=1").status_code, 302)
        self.assertEqual(employee.post("/product/1/delete", data={"csrf":token, "balance":4}).status_code, 302)
        self.assertEqual(self.balance(), 4)
        log = admin.get("/users/activity?user_id=2").get_data(as_text=True)
        self.assertIn("+4 шт.", log)
        self.assertIn("Остаток: 0 → 4 шт.", log)
        self.assertNotIn("Артикул 100001", admin.get("/users/activity?user_id=1&kind=in").get_data(as_text=True))
        self.assertEqual(employee.get("/products").status_code, 302)
        self.post("/users/2", status="active")
        self.assertEqual(employee.get("/products").status_code, 302)

    def test_rejected_application(self):
        admin = self.client
        self.client = app.app.test_client()
        self.client.get("/register")
        login = dict(username="worker", password="Warehouse-123")
        self.post("/register", **login, confirm=login["password"])
        worker = self.client
        self.client = admin
        self.post("/users/2", status="blocked")
        self.client = worker
        self.assertIn("Доступ закрыт", self.post("/login", **login))

    def test_delete_restore(self):
        self.post("/movement", product_id=1, kind="in", quantity=7, note="Партия 11")
        self.assertIn("Удалить товар?", self.client.get("/product/1/delete").get_data(as_text=True))
        self.assertEqual(self.balance(), 7)
        self.assertEqual(self.client.post("/product/1/delete", data={"balance":7}).status_code, 400)
        self.assertIn("Остаток изменился", self.post("/product/1/delete", balance=5))
        self.assertEqual(self.balance(), 7)
        self.post("/product/1/delete", balance=7)
        self.assertNotIn("Мышь", self.client.get("/products").get_data(as_text=True))
        self.assertNotIn("Мышь", self.client.get("/movement").get_data(as_text=True))
        self.assertIn("Мышь", self.client.get("/products?trash=1&q=100001").get_data(as_text=True))
        self.assertIn("Партия 11", self.client.get("/history").get_data(as_text=True))
        self.assertIn("Товар недоступен", self.post("/movement", product_id=1, kind="in", quantity=5))
        self.assertEqual(self.client.get("/product/1").status_code, 404)
        self.post("/product/1/delete", balance=7)
        with database.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) AS n FROM stock").fetchone()["n"], 0)
        self.post("/product/1/restore", balance=7)
        self.assertEqual(self.balance(), 7)
        self.assertIn("100001", self.client.get("/products").get_data(as_text=True))
        self.assertIn("Корзина пуста", self.client.get("/products?trash=1").get_data(as_text=True))
        for kind in ("delete", "restore"):
            log = self.client.get("/users/activity?kind="+kind).get_data(as_text=True)
            self.assertEqual(log.count('<article class="event">'), 1)
            self.assertIn("Остаток: 7 шт.", log)

    def test_shared_trash_history(self):
        admin = self.client
        self.post("/movement", product_id=1, kind="in", quantity=8)
        with database.connect() as db:
            db.execute("""
                INSERT INTO users (username, password_hash, status)
                SELECT 'worker', password_hash, 'active' FROM users WHERE is_admin
            """)
        self.client = employee = app.app.test_client()
        employee.get("/login")
        self.post("/login", username="worker", password=os.environ["ADMIN_PASSWORD"])
        self.post("/product/1/delete", balance=8)
        self.client = admin
        self.post("/product/1/restore", balance=8)
        for client in (admin, employee):
            overview = client.get("/").get_data(as_text=True)
            self.assertIn('id="incoming">8</b>', overview)
            self.assertIn('id="outgoing">0</b>', overview)
            feed = overview.split('<tbody>')[1].split('</tbody>')[0]
            restored, deleted, received = feed.split('<tr>')[1:]
            self.assertIn("Из корзины", restored)
            self.assertIn("admin", restored)
            self.assertIn("В корзину", deleted)
            self.assertIn("worker", deleted)
            self.assertIn("Остаток: 8 шт.", deleted)
            self.assertIn("+8 шт.", received)
            for kind, label in [("delete", "В корзину"), ("restore", "Из корзины")]:
                result = client.get(f"/history?kind={kind}&q=100001").get_data(as_text=True)
                body = result.split('<tbody>')[1].split('</tbody>')[0]
                self.assertEqual(body.count("<tr>"), 1)
                self.assertIn(label, body)

    def test_activity(self):
        self.post("/movement", kind="in", product_id=1, quantity=7, note="Склад А")
        self.post("/movement", kind="out", product_id=1, quantity=3, note="Заказ 14")
        self.post("/movement", kind="out", product_id=1, quantity=9, note="Ошибка")
        updated = dict(name="Мышь USB", category="Компьютеры", minimum=4, price="100")
        self.post("/product/1", **updated)
        self.post("/product/1", **updated)
        log = self.client.get("/users/activity").get_data(as_text=True)
        self.assertEqual(log.count('<article class="event">'), 4)
        self.assertIn("Остаток: 7 → 4 шт.", log)
        self.assertNotIn("Ошибка", log)
        self.assertIn("Цена: 12,50 ₽ → 100 ₽", log)
        self.assertIn("Категория: Офис → Компьютеры", log)
        self.assertIn("Название: Мышь → Мышь USB", log)
        self.assertIn("Минимум: 2 → 4", log)
        filtered = self.client.get("/users/activity?kind=out&q=заказ").get_data(as_text=True)
        self.assertEqual(filtered.count('<article class="event">'), 1)
        self.assertNotIn("Мышь USB", filtered)
        self.assertIn("Заказ 14", filtered)
        self.assertNotIn("Артикул 100001", self.client.get("/users/activity?end=2000-01-01").get_data(as_text=True))
        with database.connect() as db:
            today = db.execute("SELECT current_date AS day").fetchone()["day"]
        log = self.client.get(f"/users/activity?start={today}&end={today}&q=100001").get_data(as_text=True)
        self.assertEqual(log.count('<article class="event">'), 4)

    def test_activity_legacy_and_pagination(self):
        with database.connect() as db:
            db.execute("INSERT INTO movements(product_id,quantity,note) VALUES(1,1,'Без автора')")
            db.execute("""INSERT INTO movements(product_id,user_id,quantity,note)
                          SELECT 1,1,1,'Старая операция' FROM generate_series(1,31)""")
        log = self.client.get("/users/activity?kind=in").get_data(as_text=True)
        self.assertEqual(log.count('<article class="event">'), 30)
        self.assertIn('Далее', log)
        log = self.client.get("/users/activity?kind=in&page=2").get_data(as_text=True)
        self.assertEqual(log.count('<article class="event">'), 1)
        self.assertIn("Старая операция", log)
        self.assertNotIn("Без автора", log)

    def test_demo(self):
        from demo import catalog, fill_demo
        with database.connect() as db:
            db.execute("TRUNCATE product_changes, movements, products")
            fill_demo(db)
            fill_demo(db)
            rows = db.execute("SELECT name, balance FROM stock ORDER BY id").fetchall()
            self.assertEqual([(r["name"], r["balance"]) for r in rows],
                             [(p[0], p[-1]) for p in catalog])
