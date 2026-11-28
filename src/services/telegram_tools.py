
import asyncio
import json

from agents import function_tool

from src.services.telegram_store import TelegramStore
from src.services.telegram_bot_service import TelegramBotService


class TelegramTools:
    """Инструменты агента для работы с Telegram."""

    def __init__(
        self,
        store: TelegramStore,
        bot_service: TelegramBotService,
    ):
        self._store = store
        self._bot_service = bot_service

    @staticmethod
    def _to_json(data) -> str:
        return json.dumps(
            data,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    def get_tools(self) -> list:

        @function_tool
        async def get_telegram_groups() -> str:
            """
            Получить список обнаруженных групп Telegram,
            их идентификаторы и количество сообщений.
            """

            print("[TOOL] get_telegram_groups")

            groups = await asyncio.to_thread(
                self._store.list_groups
            )

            return self._to_json({
                "groups": groups,
                "count": len(groups),
            })

        @function_tool
        async def get_telegram_messages(
            chat_id: int,
            limit: int = 10,
        ) -> str:
            """
            Прочитать последние сообщения группы Telegram
            в хронологическом порядке.
            """

            print("[TOOL] get_telegram_messages")

            limit = max(1, min(limit, 10))

            messages = await asyncio.to_thread(
                self._store.list_messages,
                chat_id,
                limit,
            )

            results = []

            for message in messages:

                text = message["text"]

                results.append({
                    "message_id": message["message_id"],
                    "user_name": message["user_name"],
                    "text": text[:200],
                    "text_truncated": len(text) > 200,
                    "sent_at": message["sent_at"],
                })

            return self._to_json({
                "chat_id": chat_id,
                "messages": results,
                "count": len(results),
            })

        @function_tool
        async def send_telegram_message(
            chat_id: int,
            text: str,
        ) -> str:
            """
            Отправить сообщение в группу Telegram
            по явному запросу пользователя.
            """

            print("[TOOL] send_telegram_message")

            result = await self._bot_service.send_message(
                chat_id=chat_id,
                text=text,
            )

            return self._to_json(result)

        return [
            get_telegram_groups,
            get_telegram_messages,
            send_telegram_message,
        ]
