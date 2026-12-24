"""Для каждого теста создаю свою пустую схему PostgreSQL."""
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import app


class WarehouseTests(unittest.TestCase):
    def setUp(self):
        self.schema = "test_" + uuid4().hex
        with app.connect() as db:
            db.execute("CREATE SCHEMA " + self.schema)
        self.addCleanup(self.drop_schema)
        original_connect = app.connect

        def test_connection():
            db = original_connect()
            db.execute("SET search_path TO " + self.schema)
            return db

        mock = patch("app.connect", test_connection)
        mock.start()
        self.addCleanup(mock.stop)
        with app.connect() as db:
            db.execute(Path("schema.sql").read_text(encoding="utf-8"))

        self.client = app.app.test_client()
        self.assertEqual(self.client.get("/").status_code, 302)
        self.client.get("/login")
        self.post("/login", password=os.environ["ADMIN_PASSWORD"])
        self.product = dict(sku="A1", name="Мышь", category="Офис", price="12.50", minimum=2)
        self.post("/product", **self.product)

    def drop_schema(self):
        with app.connect() as db:
            db.execute("DROP SCHEMA " + self.schema + " CASCADE")

    def post(self, url, **data):
        with self.client.session_transaction() as session:
            data["csrf"] = session["csrf"]
        response = self.client.post(url, data=data, follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def balance(self):
        with app.connect() as db:
            return db.execute("SELECT balance FROM stock WHERE id=1").fetchone()["balance"]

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
        self.assertIn("уже есть", self.post("/product", **self.product))
        self.assertIn("Мышь", self.client.get("/products?q=мышь").get_data(as_text=True))
        self.post("/product/1", **dict(self.product, name="Мышь USB"))
        self.assertIn("Мышь USB", self.client.get("/products").get_data(as_text=True))
        self.assertEqual(self.client.post("/movement").status_code, 400)

    def test_change_selection(self):
        self.post("/product", **dict(self.product, sku="A2"))
        self.post("/movement?product_id=2", product_id=1, kind="in", quantity=3)
        self.assertEqual(self.balance(), 3)

    def test_parallel_expenses(self):
        self.post("/movement", product_id=1, kind="in", quantity=5)

        def sell():
            try:
                with app.connect() as db:
                    app.add_movement(db, 1, "out", 4, "Продажа")
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(sell), pool.submit(sell)]
            self.assertEqual(sum(task.result() for task in attempts), 1)
        self.assertEqual(self.balance(), 1)
