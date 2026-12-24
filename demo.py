"""Пример ассортимента магазина электроники. Цены и остатки условные."""
from datetime import timedelta

from database import connect

# Название, категория, цена, минимум, остаток
catalog = [
    ("Смартфон Samsung Galaxy A56 256 ГБ", "Смартфоны", 34999, 5, 14),
    ("Смартфон Apple iPhone 16 128 ГБ", "Смартфоны", 69999, 4, 2),
    ("Смартфон Xiaomi Redmi Note 14 128 ГБ", "Смартфоны", 15999, 8, 24),
    ("Смартфон realme C75 256 ГБ", "Смартфоны", 14999, 5, 11),
    ("Планшет Xiaomi Pad 7 256 ГБ", "Планшеты", 32999, 3, 8),
    ("Планшет Apple iPad Air 11 128 ГБ", "Планшеты", 59999, 3, 6),
    ("Ноутбук ASUS Vivobook 15 X1504", "Ноутбуки", 46999, 3, 9),
    ("Ноутбук Lenovo IdeaPad Slim 3", "Ноутбуки", 42999, 3, 7),
    ("Ноутбук Acer Nitro V 15", "Ноутбуки", 82999, 2, 5),
    ("Монитор Samsung Odyssey G5 27″", "Мониторы", 23999, 3, 6),
    ("Монитор AOC 24G4X 23,8″", "Мониторы", 15999, 4, 12),
    ("Процессор AMD Ryzen 5 5600", "Комплектующие", 9799, 6, 18),
    ("Видеокарта MSI GeForce RTX 4060 Ventus 2X", "Комплектующие", 34999, 3, 1),
    ("Блок питания DeepCool PK650D", "Комплектующие", 5299, 4, 10),
    ("Оперативная память Kingston FURY Beast 16 ГБ", "Комплектующие", 4599, 8, 20),
    ("SSD Samsung 990 EVO Plus 1 ТБ", "Накопители", 9999, 5, 15),
    ("Внешний диск WD Elements 2 ТБ", "Накопители", 8499, 4, 9),
    ("Мышь Razer DeathAdder Essential", "Мыши", 1999, 8, 26),
    ("Клавиатура Redragon Kumara", "Клавиатуры", 3799, 5, 10),
    ("Наушники Apple AirPods 4", "Аудио", 14999, 5, 0),
    ("Колонка Яндекс Станция Мини 3", "Аудио", 9999, 6, 18),
    ("Гарнитура HyperX Cloud III", "Аудио", 8499, 3, 8),
    ("Телевизор TCL 55C655", "Телевизоры", 44999, 2, 5),
    ("Телевизор Xiaomi TV A Pro 43″", "Телевизоры", 28999, 3, 7),
    ("Роутер TP-Link Archer AX55", "Сетевое оборудование", 5699, 4, 12),
    ("Кабель HDMI DEXP 2 м", "Кабели", 599, 10, 36),
    ("Зарядное устройство Samsung 25 Вт", "Аксессуары", 1999, 10, 3),
    ("Электрочайник Kitfort КТ-640", "Бытовая техника", 2199, 5, 14),
    ("Микроволновая печь DEXP MM-20", "Бытовая техника", 6499, 3, 6),
    ("Робот-пылесос Xiaomi Robot Vacuum S20", "Бытовая техника", 17999, 3, 9),
]


def fill_demo(db):
    if db.execute("SELECT id FROM products LIMIT 1").fetchone():
        return
    now = db.execute("SELECT now() AS time").fetchone()["time"]
    for i, (name, category, price, minimum, balance) in enumerate(catalog):
        product = db.execute("""
            INSERT INTO products (name, category, price, minimum)
            VALUES (%s, %s, %s, %s) RETURNING id
        """, (name, category, price, minimum)).fetchone()
        sold = 1 + (i * 3) % 7
        delivery = now - timedelta(days=(i * 5) % 7, minutes=i)
        sale = now - timedelta(days=i % 7, minutes=i)
        for quantity, time, note in [
            (sold, now - timedelta(days=8+i%22), "Поставка"),
            (balance, delivery, "Поставка"),
            (-sold, sale, "Продажа"),
        ]:
            if quantity:
                db.execute("""
                    INSERT INTO movements (product_id, quantity, created_at, note)
                    VALUES (%s, %s, %s, %s)
                """, (product["id"], quantity, time, note))


if __name__ == "__main__":
    with connect() as db:
        fill_demo(db)
