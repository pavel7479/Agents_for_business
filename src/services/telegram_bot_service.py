import asyncio
import re

from collections.abc import Awaitable, Callable
from uuid import UUID

from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from src.services.proposed_task_service import ProposedTaskError
from src.services.telegram_store import TelegramStore


class TelegramBotService:
    """Получение и отправка сообщений Telegram."""

    def __init__(
        self,
        token: str,
        store: TelegramStore,
        allowed_chat_id: int,
        allowed_user_id: int | None = None,
        on_task_action: Callable[[str, str], Awaitable[dict]] | None = None,
        on_new_message: Callable[[dict], Awaitable[list[dict]]] | None = None,
        on_direct_request: Callable[[str], Awaitable[str]] | None = None,
    ):
        self._token = token
        self._store = store
        self._allowed_chat_id = allowed_chat_id
        self._allowed_user_id = allowed_user_id
        self._on_task_action = on_task_action
        self._on_new_message = on_new_message
        self._on_direct_request = on_direct_request

        self._dispatcher = Dispatcher()
        self._dispatcher.message.register(self._handle_message)
        self._dispatcher.callback_query.register(
            self._handle_task_action,
            F.data.startswith("proposal:"),
        )

    @staticmethod
    def _message_data(message: Message) -> dict:
        user = message.from_user
        return {
            "chat_id": message.chat.id,
            "chat_title": message.chat.title or "Telegram",
            "message_id": message.message_id,
            "user_id": user.id if user else None,
            "user_name": user.full_name if user else "Unknown",
            "text": message.text,
            "sent_at": message.date.isoformat(),
        }

    async def _save_message(self, message: Message) -> bool:
        """Сохранение сообщения в базе знаний."""

        return await asyncio.to_thread(
            self._store.save_message,
            **self._message_data(message),
        )

    async def _handle_message(self, message: Message):
        if not message.text or not message.text.strip():
            return
        user = message.from_user
        if user is None or user.is_bot:
            return

        is_group = message.chat.id == self._allowed_chat_id
        is_owner = user.id == self._allowed_user_id
        is_private = message.chat.type == "private" and is_owner and message.chat.id == user.id

        if not is_group and not is_private:
            return

        # Явный запрос владельца обрабатываем напрямую, без предложения.
        direct = is_owner and re.match(
            r"^создай\s+задачу(?:\s|[:.,!?]|$)",
            message.text.strip(),
            flags=re.IGNORECASE,
        ) is not None

        # Личные сообщения не сохраняем в базе групповой переписки.
        if is_private:
            if direct:
                await self._handle_direct_request(message, save_reply=False)
            return

        saved = await self._save_message(message)
        if not saved:
            return

        print(f"[TELEGRAM] Сообщение сохранено: {message.message_id}")

        if direct:
            await self._handle_direct_request(message, save_reply=True)
            return

        if self._on_new_message is None:
            return

        try:
            tasks = await self._on_new_message(self._message_data(message))
        except Exception as error:
            print("[TELEGRAM EXTRACTION ERROR]", type(error).__name__)
            return

        for task in tasks:
            try:
                await self.send_task_proposal(message.chat.id, task)
            except Exception as error:
                # Поручение уже сохранено и доступно через API.
                print("[TELEGRAM PROPOSAL ERROR]", type(error).__name__)

    async def _handle_direct_request(self, message: Message, save_reply: bool):
        """Прямое обращение владельца к Todoist Assistant."""
        if self._on_direct_request is None:
            await message.answer("Прямое создание задач пока не подключено.")
            return

        try:
            answer = await self._on_direct_request(message.text.strip())
        except ProposedTaskError as error:
            answer = str(error)
        except Exception as error:
            print("[TELEGRAM DIRECT ERROR]", type(error).__name__)
            answer = (
                "Не удалось подтвердить результат. "
                "Проверьте список задач Todoist перед повтором."
            )

        try:
            reply = await message.answer(answer[:4096])
            if save_reply:
                await self._save_message(reply)
        except Exception as error:
            print("[TELEGRAM DIRECT REPLY ERROR]", type(error).__name__)

    async def run(self):
        async with Bot(token=self._token) as bot:
            print("[TELEGRAM] Получение сообщений запущено")
            await self._dispatcher.start_polling(
                bot,
                handle_signals=False,
                handle_as_tasks=False,
                close_bot_session=False,
            )

    async def stop(self):
        await self._dispatcher.stop_polling()
        print("[TELEGRAM] Получение сообщений остановлено")

    async def send_message(self, chat_id: int, text: str) -> dict:
        if chat_id != self._allowed_chat_id:
            raise ValueError("Группа не разрешена")

        text = text.strip()
        if not text:
            raise ValueError("Сообщение не может быть пустым")
        if len(text) > 4096:
            raise ValueError("Сообщение слишком длинное")

        async with Bot(token=self._token) as bot:
            message = await bot.send_message(chat_id=chat_id, text=text)
            await self._save_message(message)
            return {
                "success": True,
                "chat_id": message.chat.id,
                "message_id": message.message_id,
            }

    async def send_task_proposal(self, chat_id: int, task: dict) -> dict:
        """Публикация предлагаемой задачи с кнопками."""

        if chat_id != self._allowed_chat_id:
            raise ValueError("Группа не разрешена")
        if self._on_task_action is None or self._allowed_user_id is None:
            raise RuntimeError("Подтверждение задач не подключено")
        if task["status"] != "pending":
            raise ValueError("Задача не ожидает подтверждения")

        task_id = str(UUID(task["id"]))
        priorities = {
            1: "Обычный",
            2: "Средний",
            3: "Высокий",
            4: "Максимальный",
        }
        description = task["description"] or "Не указано"
        if len(description) > 1000:
            description = description[:1000] + "…"

        text = (
            "Обнаружено новое поручение.\n\n"
            f"Задача: {task['content']}\n"
            f"Описание: {description}\n"
            f"Срок: {task['due_date'] or 'Не указан'}\n"
            f"Приоритет: {priorities[task['priority']]}"
        )

        keyboard = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text="Создать в Todoist",
                callback_data=f"proposal:create:{task_id}",
            ),
            InlineKeyboardButton(
                text="Отклонить",
                callback_data=f"proposal:reject:{task_id}",
            ),
        ]])

        async with Bot(token=self._token) as bot:
            message = await bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=keyboard,
            )
            await self._save_message(message)
            return {
                "success": True,
                "chat_id": message.chat.id,
                "message_id": message.message_id,
            }

    async def _handle_task_action(self, callback: CallbackQuery):
        """Обработка нажатий кнопок владельцем приложения."""

        message = callback.message
        if (
            not isinstance(message, Message)
            or message.chat.id != self._allowed_chat_id
            or callback.from_user.id != self._allowed_user_id
        ):
            await callback.answer("Нет доступа", show_alert=True)
            return

        if self._on_task_action is None:
            await callback.answer("Сервис не подключён", show_alert=True)
            return

        try:
            prefix, action, raw_id = (callback.data or "").split(":")
            if prefix != "proposal" or action not in ("create", "reject"):
                raise ValueError("Неизвестное действие")
            task_id = str(UUID(raw_id))
        except ValueError:
            await callback.answer("Некорректная кнопка", show_alert=True)
            return

        # Закрываем индикатор ожидания Telegram до обращения к Todoist.
        await callback.answer("Обрабатываю запрос…")

        try:
            result = await self._on_task_action(action, task_id)
        except ProposedTaskError as error:
            await message.answer(str(error))
            return
        except Exception as error:
            print("[TELEGRAM TASK ERROR]", type(error).__name__)
            await message.answer(
                "Не удалось подтвердить результат. Проверьте статус задачи."
            )
            return

        task = result.get("task") or {}
        status = task.get("status")
        if not result.get("success") or status not in ("created", "rejected"):
            await message.answer("Изменение статуса не подтверждено.")
            return

        status_text = (
            "Задача создана в Todoist"
            if status == "created"
            else "Задача отклонена"
        )
        # Убираем кнопки только после подтверждённого результата.
        try:
            await message.edit_text(
                (message.text or "Поручение") + "\n\n" + status_text,
                reply_markup=None,
            )
        except Exception as error:
            print("[TELEGRAM BUTTON ERROR]", type(error).__name__)
            await message.answer(status_text)
