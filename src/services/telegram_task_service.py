
import asyncio

from datetime import datetime
from uuid import uuid5, NAMESPACE_URL

from src.settings import AppSettings
from src.services.knowledge_base import KnowledgeBase
from src.services.proposed_tasks import ProposedTaskStore
from src.services.task_extractor import TaskExtractor


class TelegramTaskService:
    """Извлечение поручений из сообщений Telegram."""

    def __init__(
        self,
        knowledge_base: KnowledgeBase,
        proposed_task_store: ProposedTaskStore,
    ):
        self._knowledge_base = knowledge_base
        self._proposed_task_store = proposed_task_store

    async def process_message(
        self,
        message: dict,
        settings: AppSettings,
    ) -> list[dict]:

        text = message["text"].strip()

        if not text:
            return []

        sent_at = datetime.fromisoformat(
            message["sent_at"]
        ).astimezone()

        material_id = str(
            uuid5(
                NAMESPACE_URL,
                (
                    f"telegram:"
                    f"{message['chat_id']}:"
                    f"{message['message_id']}"
                ),
            )
        )

        material = {
            "id": material_id,
            "kind": "telegram",
            "title": (
                f"Telegram: {message['chat_title']}. "
                f"Автор: {message['user_name']}. "
                f"Дата сообщения: "
                f"{sent_at.date().isoformat()}"
            ),
            "content": text,
        }

        extractor = TaskExtractor(settings)

        tasks = await extractor.extract(material)

        if not tasks:
            return []

        saved_material = await asyncio.to_thread(
            self._knowledge_base.add_material,
            title=material["title"],
            content=material["content"],
            kind="telegram",
            material_id=material_id,
        )

        new_tasks = await asyncio.to_thread(
            self._proposed_task_store.add_tasks,
            saved_material["id"],
            tasks,
        )

        print(
            f"[TELEGRAM] Новых предлагаемых задач: "
            f"{len(new_tasks)}"
        )

        return new_tasks
