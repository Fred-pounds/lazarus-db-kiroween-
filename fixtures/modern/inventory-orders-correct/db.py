"""Python 3 reference port of the legacy inventory-orders database helper."""
import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(__file__), "store.db")


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn
