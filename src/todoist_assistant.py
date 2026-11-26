
import json

from collections import deque
from datetime import date
from pathlib import Path

from agents import Agent, Runner, ModelSettings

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
        self._model_provider = model_provider
        self._todoist_tools = TodoistTools(todoist_client)
        self._instructions = self._load_prompt()

        self._history = deque(
            maxlen=self.MAX_HISTORY_MESSAGES
        )

        self._agent = Agent(
            name="Todoist Assistant",
            instructions=self._get_instructions,
            model=self._model_provider.get_model(),
            tools=self._todoist_tools.get_tools(),
            model_settings=ModelSettings(
                max_tokens=512,
                store=False,
            ),
        )

    def _load_prompt(self) -> str:
        """Загрузка системного промпта."""

        return self.PROMPT_PATH.read_text(
            encoding="utf-8"
        )

    def _get_instructions(self, context, agent) -> str:
        """Добавление актуальной даты в промпт."""

        return (
            f"{self._instructions}\n\n"
            f"Текущая дата: {date.today().isoformat()}"
        )

    def _get_history(self) -> list:
        """Получение ограниченной истории диалога."""

        history = list(self._history)

        while history:
            history_size = len(
                json.dumps(
                    history,
                    ensure_ascii=False,
                ).encode("utf-8")
            )

            if history_size <= self.MAX_HISTORY_BYTES:
                break

            # Удаляем самую старую пару сообщений
            history = history[2:]

        return history

    def clear_history(self) -> None:
        """Очистка истории диалога."""

        self._history.clear()

    async def run(self, message: str):
        """Выполнение запроса с учётом истории."""

        message = message.strip()

        if not message:
            raise ValueError(
                "Сообщение не может быть пустым"
            )

        user_message = {
            "role": "user",
            "content": message,
        }

        messages = self._get_history()
        messages.append(user_message)

        result = await Runner.run(
            self._agent,
            input=messages,
            max_turns=6,
        )

        self._history.append(user_message)

        self._history.append({
            "role": "assistant",
            "content": str(result.final_output),
        })

        return result
