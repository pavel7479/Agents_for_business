
from datetime import date
from pathlib import Path

from agents import Agent, ModelSettings

from src.providers.university_model_provider import (
    UniversityModelProvider,
)
from src.services.telegram_store import TelegramStore
from src.services.telegram_bot_service import TelegramBotService
from src.services.telegram_tools import TelegramTools


class TelegramAssistant:
    """AI-агент для работы с Telegram."""

    PROMPT_PATH = (
        Path(__file__).resolve().parents[1]
        / "prompts"
        / "telegram_assistant.txt"
    )

    def __init__(
        self,
        model_provider: UniversityModelProvider,
        telegram_store: TelegramStore,
        bot_service: TelegramBotService,
    ):

        self._prompt = self.PROMPT_PATH.read_text(
            encoding="utf-8"
        ).strip()

        self._agent = Agent(
            name="Telegram Assistant",

            instructions=self._get_instructions,

            model=model_provider.get_model(),

            tools=TelegramTools(
                store=telegram_store,
                bot_service=bot_service,
            ).get_tools(),

            model_settings=ModelSettings(
                max_tokens=768,
                store=False,
                tool_choice="required",
            ),

            reset_tool_choice=True,
        )

    def _get_instructions(
        self,
        context,
        agent,
    ) -> str:

        return (
            self._prompt
            + "\n\n"
            + f"Текущая дата: {date.today().isoformat()}"
        )

    @property
    def agent(self) -> Agent:
        """Возвращает агента для подключения к Supervisor."""

        return self._agent
