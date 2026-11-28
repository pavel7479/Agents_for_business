
import sqlite3

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


BASE_DIR = Path(__file__).resolve().parents[2]


class KnowledgeBase:
    """Единая база знаний AI-агента."""

    def __init__(
        self,
        db_path: Path | None = None,
    ):

        self.db_path = (
            Path(db_path)
            if db_path is not None
            else BASE_DIR / "data" / "knowledge.db"
        )

        self.db_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        self._initialize()

    def _connect(self) -> sqlite3.Connection:

        connection = sqlite3.connect(self.db_path)

        connection.row_factory = sqlite3.Row

        return connection

    @staticmethod
    def _create_materials_table(
        connection: sqlite3.Connection,
        table_name: str,
    ) -> None:
        # Имена таблиц задаются только внутри класса.
        if table_name not in ("materials", "materials_new"):
            raise ValueError("Недопустимое имя таблицы")

        connection.execute(f"""
            CREATE TABLE {table_name} (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                kind TEXT NOT NULL
                    CHECK (kind IN ('document', 'meeting', 'telegram')),
                content TEXT NOT NULL,
                filename TEXT,
                created_at TEXT NOT NULL
            )
        """)

    def _initialize(self) -> None:
        """Создание таблицы или миграция существующей базы."""

        with closing(self._connect()) as connection:

            # Не допускаем каскадного удаления связанных задач
            # при замене таблицы materials. Настройка действует
            # только на это соединение.
            connection.execute("PRAGMA foreign_keys = OFF")

            with connection:
                connection.execute("BEGIN IMMEDIATE")

                row = connection.execute("""
                    SELECT sql FROM sqlite_master
                    WHERE type = 'table' AND name = 'materials'
                """).fetchone()

                if row is None:
                    self._create_materials_table(
                        connection, "materials"
                    )
                    return

                if "'telegram'" in row["sql"]:
                    return

                self._create_materials_table(
                    connection, "materials_new"
                )

                connection.execute("""
                    INSERT INTO materials_new (
                        id, title, kind, content, filename, created_at
                    )
                    SELECT
                        id, title, kind, content, filename, created_at
                    FROM materials
                """)

                connection.execute("DROP TABLE materials")
                connection.execute(
                    "ALTER TABLE materials_new RENAME TO materials"
                )

                # При нарушении ссылочной целостности вся
                # транзакция откатывается, включая замену таблицы.
                if connection.execute(
                    "PRAGMA foreign_key_check"
                ).fetchone() is not None:
                    raise RuntimeError(
                        "Нарушена ссылочная целостность базы знаний"
                    )

            print("[KNOWLEDGE] Добавлен тип материалов telegram")

    def add_material(
        self,
        title: str,
        content: str,
        kind: str = "document",
        filename: str | None = None,
        *,
        material_id: str | None = None,
    ) -> dict:
        """Сохранение материала; заданный ID позволяет избежать дублей."""

        title = title.strip()
        content = content.strip()

        if not title:
            raise ValueError("Название не указано")

        if not content:
            raise ValueError("Материал не содержит текста")

        if kind not in ("document", "meeting", "telegram"):
            raise ValueError("Неизвестный тип материала")

        material = {
            "id": material_id if material_id is not None else str(uuid4()),
            "title": title,
            "kind": kind,
            "content": content,
            "filename": filename,
            "created_at": datetime.now(
                timezone.utc
            ).isoformat(),
        }

        with closing(self._connect()) as connection:

            with connection:

                connection.execute(
                    """
                    INSERT INTO materials (
                        id,
                        title,
                        kind,
                        content,
                        filename,
                        created_at
                    )
                    VALUES (
                        :id,
                        :title,
                        :kind,
                        :content,
                        :filename,
                        :created_at
                    )
                    ON CONFLICT(id) DO NOTHING
                    """,
                    material,
                )

                row = connection.execute(
                    "SELECT * FROM materials WHERE id = ?",
                    (material["id"],),
                ).fetchone()

                saved = dict(row)

                if saved["kind"] != kind:
                    raise ValueError(
                        "Идентификатор уже используется другим типом материала"
                    )

        return saved

    def list_materials(
        self,
        kind: str | None = None,
    ) -> list[dict]:
        """Получение списка материалов без полного текста."""

        query = """
            SELECT
                id,
                title,
                kind,
                filename,
                created_at
            FROM materials
        """

        parameters = []

        if kind is not None:

            query += " WHERE kind = ?"

            parameters.append(kind)

        query += " ORDER BY created_at DESC"

        with closing(self._connect()) as connection:

            rows = connection.execute(
                query,
                parameters,
            ).fetchall()

        return [dict(row) for row in rows]

    def get_material(
        self,
        material_id: str,
    ) -> dict | None:
        """Получение полного содержимого материала."""

        with closing(self._connect()) as connection:

            row = connection.execute(
                """
                SELECT *
                FROM materials
                WHERE id = ?
                """,
                (material_id,),
            ).fetchone()

        return dict(row) if row else None

    def search(
        self,
        query: str,
        limit: int = 5,
    ) -> list[dict]:
        """Простой текстовый поиск по базе знаний."""

        query = query.strip().casefold()

        if not query:
            return []

        with closing(self._connect()) as connection:

            rows = connection.execute(
                "SELECT * FROM materials"
            ).fetchall()

        results = []

        for row in rows:

            material = dict(row)

            title = material["title"].casefold()

            content = material["content"].casefold()

            position = content.find(query)

            if query not in title and position == -1:
                continue

            start = max(0, position - 200)

            end = start + 1000

            results.append({
                "id": material["id"],
                "title": material["title"],
                "kind": material["kind"],
                "fragment": material["content"][start:end],
            })

        return results[:max(1, min(limit, 10))]
