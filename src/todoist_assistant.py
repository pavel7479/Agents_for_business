
import json

from datetime import date
from pathlib import Path
from uuid import uuid4

from agents import (
    Agent,
    Runner,
    RunConfig,
    SQLiteSession,
    ModelSettings,
)

from src.providers.university_model_provider import (
    UniversityModelProvider,
)

from src.services.todoist_client import TodoistClient
from src.services.todoist_tools import TodoistTools


class TodoistAssistant:
    """AI-ассистент для управления задачами Todoist."""

    PROMPT_PATH = (
        Path(__file__).resolve().parents[1]
        / "prompts"
        / "todoist_assistant.txt"
    )

    MAX_HISTORY_MESSAGES = 6
    MAX_HISTORY_BYTES = 2000

    def __init__(
        self,
        model_provider: UniversityModelProvider,
        todoist_client: TodoistClient,
    ):

        self._prompt = self.PROMPT_PATH.read_text(
            encoding="utf-8"
        ).strip()

        # Штатная память OpenAI Agents SDK.
        self._session = SQLiteSession(
            session_id=str(uuid4())
        )

        # Настройки передачи истории модели.
        self._run_config = RunConfig(
            session_input_callback=self._filter_history,
        )

        self._agent = Agent(
            name="Todoist Assistant",
            instructions=self._get_instructions,
            model=model_provider.get_model(),

            tools=TodoistTools(
                todoist_client
            ).get_tools(),

            model_settings=ModelSettings(
                max_tokens=512,
                store=False,
            ),
        )

    def _get_instructions(
        self,
        context,
        agent,
    ) -> str:
        """Формирование системного промпта."""

        return (
            self._prompt
            + "\n\n"
            + f"Текущая дата: {date.today().isoformat()}"
        )

    def _filter_history(
        self,
        history: list,
        new_input: list,
    ) -> list:
        """Ограничение истории перед отправкой модели."""

        # SDK хранит полную историю, включая
        # вызовы инструментов и их результаты.
        #
        # В модель повторно передаём только
        # сообщения пользователя и агента.

        messages = [
            item
            for item in history
            if item.get("role") in (
                "user",
                "assistant",
            )
            and item.get("type", "message") == "message"
        ]

        messages = messages[
            -self.MAX_HISTORY_MESSAGES:
        ]

        # Ограничиваем размер истории в байтах.

        while messages:

            history_size = len(
                json.dumps(
                    messages,
                    ensure_ascii=False,
                ).encode("utf-8")
            )

            if history_size <= self.MAX_HISTORY_BYTES:
                break

            messages.pop(0)

        # История не должна начинаться
        # с ответа на уже удалённый запрос.

        while (
            messages
            and messages[0].get("role") != "user"
        ):
            messages.pop(0)

        return messages + new_input

    def clear_history(self) -> None:
        """Создание новой чистой сессии."""

        self._session.close()

        self._session = SQLiteSession(
            session_id=str(uuid4())
        )

    async def run(
        self,
        message: str,
    ):
        """Выполнение запроса пользователя."""

        message = message.strip()

        if not message:
            raise ValueError(
                "Сообщение не может быть пустым"
            )

        result = await Runner.run(
            self._agent,
            input=message,
            session=self._session,
            run_config=self._run_config,
            max_turns=6,
        )

        return result
