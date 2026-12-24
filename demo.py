"""Пример каталога и истории складских операций."""
from datetime import timedelta
from app import connect

# Название, категория, цена за штуку, минимальный запас
products = [
    ("Наушники Sony WH-CH520", "Аудио", 4990, 5),
    ("Мышь Logitech M185", "Мыши", 1290, 8),
    ("Клавиатура Keychron K2", "Клавиатуры", 7990, 5),
    ("Колонка JBL Go 4", "Аудио", 3590, 6),
    ("Монитор Xiaomi A27i", "Мониторы", 12990, 4),
    ("Наушники JBL Tune 520BT", "Аудио", 3990, 6),
    ("SSD Kingston NV3 1 ТБ", "Накопители", 6190, 7),
    ("Кабель USB-C 1 м", "Кабели", 390, 10),
    ("Мышь Logitech G102", "Мыши", 1990, 5),
    ("Клавиатура Logitech K380", "Клавиатуры", 3490, 4),
    ("Флешка SanDisk 64 ГБ", "Накопители", 690, 8),
    ("Монитор LG 24MP400", "Мониторы", 10490, 3),
]


def fill_demo():
    with connect() as db:
        if db.execute("SELECT id FROM products LIMIT 1").fetchone():
            print("В каталоге уже есть товары. Оставляю данные без изменений.")
            return
        now = db.execute("SELECT now() AS time").fetchone()["time"]
        ids = []
        def record(index, quantity, time, note):
            db.execute("""
                INSERT INTO movements (product_id, quantity, created_at, note)
                VALUES (%s, %s, %s, %s)
            """, (ids[index], quantity, time, note))

        for i, product in enumerate(products):
            row = db.execute("""
                INSERT INTO products (sku, name, category, price, minimum)
                VALUES (%s, %s, %s, %s, %s) RETURNING id
            """, (f"EL-{1001+i}", *product)).fetchone()
            ids.append(row["id"])
            record(i, [6, 8, 10, 12][i] if i < 4 else 52, now - timedelta(days=31), "Начальный остаток")
        for day in range(29, 6, -1):
            record(4 + day % 8, 12 + day % 6 * 5, now - timedelta(days=day), "Поставка")
            record(4 + day % 8, -(7 + day % 5 * 4), now - timedelta(days=day), "Продажа")
        for i, amount in enumerate([6, 7, 8, 9]):
            record(i, -amount, now - timedelta(days=7), "Продажа")
        for i, (received, sold) in enumerate(zip([28, 54, 37, 76, 52, 65, 92], [12, 24, 19, 38, 29, 46, 34])):
            time = now - timedelta(days=6-i)
            record(i+4, received, time.replace(minute=0, second=0), "Поставка от поставщика")
            record(i+4, -sold, time, "Продажа в магазине")
    print("Пример загружен")


if __name__ == "__main__":
    fill_demo()
