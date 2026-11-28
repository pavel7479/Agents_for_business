

import json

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
from src.services.knowledge_base import KnowledgeBase
from src.services.telegram_store import TelegramStore
from src.services.telegram_bot_service import TelegramBotService

from src.todoist_assistant import TodoistAssistant
from src.knowledge_assistant import KnowledgeAssistant
from src.telegram_assistant import TelegramAssistant


class SupervisorAssistant:
    """Главный агент приложения."""

    PROMPT_PATH = (
        Path(__file__).resolve().parents[1]
        / "prompts"
        / "supervisor.txt"
    )

    MAX_HISTORY_MESSAGES = 6
    MAX_HISTORY_BYTES = 2000

    def __init__(
        self,
        model_provider: UniversityModelProvider,
        todoist_client: TodoistClient,
        knowledge_base: KnowledgeBase,
        telegram_store: TelegramStore | None = None,
        bot_service: TelegramBotService | None = None,
    ):

        self._prompt = self.PROMPT_PATH.read_text(
            encoding="utf-8"
        ).strip()

        self._todoist = TodoistAssistant(
            model_provider=model_provider,
            todoist_client=todoist_client,
        )

        self._knowledge = KnowledgeAssistant(
            model_provider=model_provider,
            knowledge_base=knowledge_base,
        )

        handoffs = [
            self._todoist._agent,
            self._knowledge._agent,
        ]

        self._telegram = None

        if telegram_store is not None and bot_service is not None:

            self._telegram = TelegramAssistant(
                model_provider=model_provider,
                telegram_store=telegram_store,
                bot_service=bot_service,
            )

            handoffs.append(self._telegram.agent)

        else:

            self._prompt += (
                "\n\nTelegram пока не подключён. "
                "Не утверждай, что можешь читать "
                "или отправлять сообщения Telegram."
            )

        self._session = SQLiteSession(
            session_id=str(uuid4())
        )

        self._run_config = RunConfig(
            session_input_callback=self._filter_history,
        )

        self._agent = Agent(
            name="Supervisor",

            instructions=self._prompt,

            model=model_provider.get_model(),

            handoffs=handoffs,

            model_settings=ModelSettings(
                max_tokens=512,
                store=False,
            ),
        )

    def _filter_history(
        self,
        history: list,
        new_input: list,
    ) -> list:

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

        while (
            messages
            and messages[0].get("role") != "user"
        ):
            messages.pop(0)

        return messages + new_input

    async def run(
        self,
        message: str,
    ):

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
            max_turns=8,
        )

        print(
            f"[AGENT] {result.last_agent.name}"
        )

        return result

