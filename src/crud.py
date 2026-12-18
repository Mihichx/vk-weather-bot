import os
import sqlite3
from datetime import date

path_db = "data/bot_stats.db"


# 1. Инициализация БД
def init_db():
    os.makedirs("data", exist_ok=True)
    with sqlite3.connect(path_db) as conn:
        cursor = conn.cursor()
        # Составной PRIMARY KEY (user_id, stat_date) позволяет хранить по 1 записи на каждый день
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS stats (
                user_id INTEGER,
                stat_date TEXT,
                score TEXT,
                PRIMARY KEY (user_id, stat_date)
            )
        """)


# CREATE — Добавить запись за конкретный день (по умолчанию — сегодня)
def add_stat(user_id: int, score: str, day: str | None = None):
    day = day or date.today().isoformat()  # Формат 'YYYY-MM-DD', например '2026-12-18'
    with sqlite3.connect(path_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "INSERT OR IGNORE INTO stats (user_id, stat_date, score) VALUES (?, ?, ?)",
            (user_id, day, score),
        )


# READ (один день) — Прочитать запись за конкретную дату (по умолчанию — сегодня)
def get_stat_by_day(user_id: int, day: str | None = None):
    day = day or date.today().isoformat()
    with sqlite3.connect(path_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT score FROM stats WHERE user_id = ? AND stat_date = ?",
            (user_id, day),
        )
        result = cursor.fetchone()
        return result[0] if result else None


# READ (все дни) — Получить всю историю пользователя по дням
def get_all_stats(user_id: int):
    with sqlite3.connect(path_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT stat_date, score FROM stats WHERE user_id = ? ORDER BY stat_date DESC",
            (user_id,),
        )
        # Вернет список кортежей: [('2026-12-18', '100'), ('2026-12-17', '80')]
        return cursor.fetchall()


# UPDATE — Изменить запись за конкретный день (по умолчанию — сегодня)
def update_stat(user_id: int, new_score: str, day: str | None = None):
    day = day or date.today().isoformat()
    with sqlite3.connect(path_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE stats SET score = ? WHERE user_id = ? AND stat_date = ?",
            (new_score, user_id, day),
        )


# DELETE — Удалить запись за конкретный день (по умолчанию — сегодня)
def delete_stat(user_id: int, day: str | None = None):
    day = day or date.today().isoformat()
    with sqlite3.connect(path_db) as conn:
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM stats WHERE user_id = ? AND stat_date = ?",
            (user_id, day),
        )


init_db()
