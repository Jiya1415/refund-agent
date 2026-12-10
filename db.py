"""Tiny SQLite 'shop' with fake orders. Everything here is made-up data."""
import sqlite3, random
from datetime import date, timedelta

DB_PATH = "shop.db"

def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = connect()
    conn.executescript("""
    DROP TABLE IF EXISTS orders; DROP TABLE IF EXISTS refunds; DROP TABLE IF EXISTS audit_log;
    CREATE TABLE orders(order_id TEXT PRIMARY KEY, customer TEXT, item TEXT, category TEXT,
        price REAL, status TEXT, delivered_date TEXT, used INTEGER);
    CREATE TABLE refunds(id INTEGER PRIMARY KEY AUTOINCREMENT, order_id TEXT, amount REAL,
        status TEXT, reason TEXT, created_at TEXT);
    CREATE TABLE audit_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP,
        session TEXT, kind TEXT, detail TEXT);
    """)
    random.seed(7)
    today = date.today()
    items = [("Running shoes","footwear",3499),("Laptop bag","bags",1999),("Wireless earbuds","electronics",4999),
             ("Gaming laptop","electronics",89999),("Gift card 2000","gift_card",2000),("Cotton T-shirt","clothing",799),
             ("Smart watch","electronics",12999),("Backpack","bags",2599),("Jeans","clothing",1899),("Bluetooth speaker","electronics",3999)]
    names = ["Asha","Ravi","Meera","Karan","Sana","Vikram","Neha","Arjun"]
    rows = []
    for i in range(1, 31):
        item, cat, price = items[(i - 1) % len(items)]
        status = "shipped" if i % 11 == 0 else "delivered"
        delivered = None if status == "shipped" else str(today - timedelta(days=random.choice([2,5,10,20,28,35,50,70])))
        used = 1 if random.random() < 0.25 else 0
        rows.append((f"ORD-{1000+i}", names[i % len(names)], item, cat, price, status, delivered, used))
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit(); conn.close()

if __name__ == "__main__":
    init_db()
    print("Created shop.db with 30 fake orders.")
