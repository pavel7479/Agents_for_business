
import sqlite3

from contextlib import closing
from pathlib import Path


class TelegramStore:
    """Хранение групп и сообщений Telegram."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self):
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("""
                    CREATE TABLE IF NOT EXISTS telegram_messages (
                        chat_id INTEGER NOT NULL,
                        chat_title TEXT NOT NULL,
                        message_id INTEGER NOT NULL,
                        user_id INTEGER,
                        user_name TEXT NOT NULL,
                        text TEXT NOT NULL,
                        sent_at TEXT NOT NULL,

                        PRIMARY KEY (chat_id, message_id)
                    )
                """)

    def save_message(
        self,
        chat_id: int,
        chat_title: str,
        message_id: int,
        user_id: int | None,
        user_name: str,
        text: str,
        sent_at: str,
    ) -> bool:
        """Сохранение сообщения без дублирования."""

        with closing(self._connect()) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO telegram_messages (
                        chat_id,
                        chat_title,
                        message_id,
                        user_id,
                        user_name,
                        text,
                        sent_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chat_id,
                        chat_title,
                        message_id,
                        user_id,
                        user_name,
                        text,
                        sent_at,
                    ),
                )

                return cursor.rowcount == 1

    def list_groups(self) -> list[dict]:
        """Список обнаруженных групп."""

        with closing(self._connect()) as connection:
            rows = connection.execute("""
                SELECT
                    chat_id,
                    chat_title,
                    message_count,
                    sent_at AS last_message_at
                FROM (
                    SELECT
                        chat_id,
                        chat_title,
                        sent_at,
                        COUNT(*) OVER (
                            PARTITION BY chat_id
                        ) AS message_count,
                        ROW_NUMBER() OVER (
                            PARTITION BY chat_id
                            ORDER BY message_id DESC
                        ) AS row_number
                    FROM telegram_messages
                )
                WHERE row_number = 1
                ORDER BY last_message_at DESC
            """).fetchall()

        return [dict(row) for row in rows]

    def list_messages(
        self,
        chat_id: int,
        limit: int = 50,
    ) -> list[dict]:
        """Получение последних сообщений группы."""

        limit = max(1, min(limit, 500))

        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT *
                FROM telegram_messages
                WHERE chat_id = ?
                ORDER BY message_id DESC
                LIMIT ?
                """,
                (chat_id, limit),
            ).fetchall()

        return [dict(row) for row in reversed(rows)]
