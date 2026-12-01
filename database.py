from contextlib import closing
import sqlite3


DB_PATH = "database.db"


def init_db(db_path: str = DB_PATH) -> None:
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS voice_statistics (
                    user_id INTEGER PRIMARY KEY,
                    total_seconds INTEGER DEFAULT 0
            )''')
    finally:
        conn.close()


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def add_voice_time(user_id: int, total_seconds: int, db_path: str = DB_PATH) -> None:
    with closing(get_connection(db_path)) as conn:
        conn.execute('''
            INSERT INTO voice_statistics (user_id, total_seconds)
            VALUES (?, ?)
            ON CONFLICT (user_id)
            DO UPDATE SET total_seconds = total_seconds + excluded.total_seconds
        ''', (user_id, total_seconds))
        conn.commit()


def get_voice_time(user_id: int, db_path: str = DB_PATH) -> int | None:
    with closing(get_connection(db_path)) as conn:
        result = conn.execute('''
            SELECT total_seconds
            FROM voice_statistics
            WHERE user_id = ?
        ''', (user_id,)).fetchone()
    return result["total_seconds"] if result is not None else None


def get_leaderboard(db_path: str = DB_PATH) -> list[tuple[int, int, int] | None]:
    with closing(get_connection(db_path)) as conn:
        result = conn.execute('''
            SELECT user_id,
            total_seconds,
            RANK() OVER (ORDER BY total_seconds DESC) AS positon
            FROM voice_statistics
        ''').fetchall()
    return result if result is not None else []