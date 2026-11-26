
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

from src.services.knowledge_base import KnowledgeBase
from src.services.knowledge_tools import KnowledgeTools


class KnowledgeAssistant:
    """AI-агент для работы с базой знаний."""

    PROMPT_PATH = (
        Path(__file__).resolve().parents[1]
        / "prompts"
        / "knowledge_assistant.txt"
    )

    MAX_HISTORY_MESSAGES = 6
    MAX_HISTORY_BYTES = 2000

    def __init__(
        self,
        model_provider: UniversityModelProvider,
        knowledge_base: KnowledgeBase,
    ):

        self._prompt = self.PROMPT_PATH.read_text(
            encoding="utf-8"
        ).strip()

        self._session = SQLiteSession(
            session_id=str(uuid4())
        )

        self._run_config = RunConfig(
            session_input_callback=self._filter_history,
        )

        self._agent = Agent(
            name="Knowledge Assistant",

            instructions=self._get_instructions,

            model=model_provider.get_model(),

            tools=KnowledgeTools(
                knowledge_base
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

    def clear_history(self) -> None:

        self._session.close()

        self._session = SQLiteSession(
            session_id=str(uuid4())
        )

    async def run(
        self,
        message: str,
    ):

        message = message.strip()

        if not message:
            raise ValueError(
                "Сообщение не может быть пустым"
            )

        return await Runner.run(
            self._agent,
            input=message,
            session=self._session,
            run_config=self._run_config,
            max_turns=6,
        )
