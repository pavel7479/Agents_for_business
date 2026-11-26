
import sqlite3

from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class ProposedTaskData(BaseModel):
    """Структура предлагаемой задачи."""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    content: str = Field(
        min_length=1,
        max_length=500,
    )

    description: str = Field(
        default="",
        max_length=4000,
    )

    due_date: date | None = None

    priority: int = Field(
        default=1,
        ge=1,
        le=4,
        strict=True,
    )


class ProposedTaskStore:
    """Хранилище предлагаемых задач."""

    def __init__(self, db_path: Path):

        self.db_path = Path(db_path)

        self._initialize()

    def _connect(self) -> sqlite3.Connection:

        connection = sqlite3.connect(self.db_path)

        connection.row_factory = sqlite3.Row

        connection.execute("PRAGMA foreign_keys = ON")

        return connection

    def _initialize(self) -> None:

        with closing(self._connect()) as connection:

            with connection:

                connection.execute("""
                    CREATE TABLE IF NOT EXISTS proposed_tasks (
                        id TEXT PRIMARY KEY,
                        source_id TEXT NOT NULL,
                        extraction_key TEXT NOT NULL,
                        content TEXT NOT NULL,
                        description TEXT NOT NULL,
                        due_date TEXT,
                        priority INTEGER NOT NULL
                            CHECK (priority BETWEEN 1 AND 4),
                        status TEXT NOT NULL DEFAULT 'pending'
                            CHECK (status IN ('pending', 'created')),
                        todoist_id TEXT,
                        created_at TEXT NOT NULL,

                        FOREIGN KEY (source_id)
                            REFERENCES materials(id),

                        UNIQUE (source_id, extraction_key)
                    )
                """)

    def add_tasks(
        self,
        source_id: str,
        tasks: list[ProposedTaskData],
    ) -> list[dict]:
        """Сохранение обнаруженных поручений."""

        task_ids = []

        with closing(self._connect()) as connection:

            with connection:

                for task in tasks:

                    task_id = str(uuid4())

                    data = task.model_dump(mode="json")

                    cursor = connection.execute(
                        """
                        INSERT INTO proposed_tasks (
                            id,
                            source_id,
                            extraction_key,
                            content,
                            description,
                            due_date,
                            priority,
                            status,
                            created_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)

                        ON CONFLICT (
                            source_id,
                            extraction_key
                        ) DO NOTHING
                        """,
                        (
                            task_id,
                            source_id,
                            task.content.casefold(),
                            data["content"],
                            data["description"],
                            data["due_date"],
                            data["priority"],
                            "pending",
                            datetime.now(
                                timezone.utc
                            ).isoformat(),
                        ),
                    )

                    if cursor.rowcount == 1:

                        task_ids.append(task_id)

        return [
            self.get_task(task_id)
            for task_id in task_ids
        ]

    def list_tasks(self) -> list[dict]:
        """Получение всех предлагаемых задач."""

        with closing(self._connect()) as connection:

            rows = connection.execute("""
                SELECT
                    proposed_tasks.*,
                    materials.title AS source_title,
                    materials.kind AS source_kind
                FROM proposed_tasks
                JOIN materials
                    ON materials.id = proposed_tasks.source_id
                ORDER BY
                    CASE proposed_tasks.status
                        WHEN 'pending' THEN 0
                        ELSE 1
                    END,
                    proposed_tasks.created_at DESC
            """).fetchall()

        return [dict(row) for row in rows]

    def get_task(
        self,
        task_id: str,
    ) -> dict | None:
        """Получение конкретной задачи."""

        with closing(self._connect()) as connection:

            row = connection.execute(
                """
                SELECT
                    proposed_tasks.*,
                    materials.title AS source_title,
                    materials.kind AS source_kind
                FROM proposed_tasks
                JOIN materials
                    ON materials.id = proposed_tasks.source_id
                WHERE proposed_tasks.id = ?
                """,
                (task_id,),
            ).fetchone()

        return dict(row) if row else None

    def update_task(
        self,
        task_id: str,
        task: ProposedTaskData,
    ) -> dict | None:
        """Редактирование задачи до отправки в Todoist."""

        data = task.model_dump(mode="json")

        with closing(self._connect()) as connection:

            with connection:

                cursor = connection.execute(
                    """
                    UPDATE proposed_tasks
                    SET
                        content = ?,
                        description = ?,
                        due_date = ?,
                        priority = ?
                    WHERE id = ?
                        AND status = 'pending'
                    """,
                    (
                        data["content"],
                        data["description"],
                        data["due_date"],
                        data["priority"],
                        task_id,
                    ),
                )

                updated = cursor.rowcount == 1

        if not updated:
            return None

        return self.get_task(task_id)

    def mark_created(
        self,
        task_id: str,
        todoist_id: str,
    ) -> dict | None:
        """Отметка об успешном создании задачи в Todoist."""

        if not todoist_id:
            raise ValueError("Не указан ID задачи Todoist")

        with closing(self._connect()) as connection:

            with connection:

                cursor = connection.execute(
                    """
                    UPDATE proposed_tasks
                    SET
                        status = 'created',
                        todoist_id = ?
                    WHERE id = ?
                        AND status = 'pending'
                    """,
                    (
                        todoist_id,
                        task_id,
                    ),
                )

                updated = cursor.rowcount == 1

        if not updated:
            return None

        return self.get_task(task_id)
