
import json

from pathlib import Path
from uuid import uuid4

from agents.mcp import MCPServerStreamableHttp
from pydantic import BaseModel, ConfigDict

from src.settings import AppSettings
from src.services.proposed_tasks import ProposedTaskData


class ExtractionResult(BaseModel):
    """Результат извлечения поручений."""

    model_config = ConfigDict(extra="forbid")

    tasks: list[ProposedTaskData]


class TaskExtractor:
    """Извлечение поручений через MCP университета."""

    PROMPT_PATH = (
        Path(__file__).resolve().parents[2]
        / "prompts"
        / "task_extraction.txt"
    )

    MODEL_NAME = "gpt-6-luna"

    MAX_OUTPUT_TOKENS = 1024

    CHUNK_SIZE = 1800
    CHUNK_OVERLAP = 200

    def __init__(self, settings: AppSettings):

        settings.validate()

        self._settings = settings

        self._prompt = self.PROMPT_PATH.read_text(
            encoding="utf-8"
        ).strip()

    def _split_text(
        self,
        text: str,
    ) -> list[str]:
        """Разбиение длинного материала на фрагменты."""

        text = text.strip()

        if not text:
            raise ValueError(
                "Материал не содержит текста"
            )

        chunks = []

        start = 0

        while start < len(text):

            end = min(
                start + self.CHUNK_SIZE,
                len(text),
            )

            if end < len(text):

                boundary = text.rfind(
                    "\n\n",
                    start + self.CHUNK_SIZE // 2,
                    end,
                )

                if boundary != -1:
                    end = boundary

            chunks.append(
                text[start:end].strip()
            )

            if end >= len(text):
                break

            start = max(
                start + 1,
                end - self.CHUNK_OVERLAP,
            )

        return chunks

    def _build_prompt(
        self,
        material: dict,
        chunk: str,
    ) -> str:
        """Формирование запроса к модели."""

        source = {
            "title": material["title"],
            "kind": material["kind"],
            "content": chunk,
        }

        return (
            self._prompt
            + "\n\n"
            + "Исходный материал:\n"
            + json.dumps(
                source,
                ensure_ascii=False,
            )
        )

    @staticmethod
    def _parse_response(
        response,
    ) -> list[ProposedTaskData]:
        """Разбор и валидация ответа MCP."""

        if response.is_error:

            raise RuntimeError(
                "MCP вернул ошибку генерации"
            )

        parts = [
            item.text
            for item in response.content
            if item.type == "text"
        ]

        if not parts:

            raise RuntimeError(
                "MCP вернул пустой ответ"
            )

        try:

            payload = json.loads(
                "\n".join(parts)
            )

        except json.JSONDecodeError:

            raise RuntimeError(
                "Некорректный JSON ответа MCP"
            ) from None

        if not isinstance(payload, dict):

            raise RuntimeError(
                "Некорректная структура ответа MCP"
            )

        model_response = payload.get("response")

        if not isinstance(model_response, dict):

            raise RuntimeError(
                "В ответе MCP отсутствует response"
            )

        if model_response.get("status") != "completed":

            raise RuntimeError(
                "Модель не завершила генерацию"
            )

        output_parts = []

        for item in model_response.get("output", []):

            if item.get("type") != "message":
                continue

            for content in item.get("content", []):

                if content.get("type") == "output_text":

                    output_parts.append(
                        content["text"]
                    )

        if not output_parts:

            raise RuntimeError(
                "Ответ модели не содержит текста"
            )

        text = "\n".join(output_parts).strip()

        if text.startswith("```"):

            lines = text.splitlines()

            if lines[-1].strip() == "```":

                text = "\n".join(
                    lines[1:-1]
                ).strip()

        result = ExtractionResult.model_validate_json(
            text
        )

        return result.tasks

    async def extract(
        self,
        material: dict,
    ) -> list[ProposedTaskData]:
        """Извлечение задач из материала."""

        chunks = self._split_text(
            material["content"]
        )

        tasks = {}

        async with MCPServerStreamableHttp(
            name="Neural University MCP",

            params={
                "url": self._settings.mcp_server_url,

                "headers": {
                    "Authorization": (
                        f"Bearer "
                        f"{self._settings.mcp_api_token}"
                    ),
                },
            },

            client_session_timeout_seconds=90,

        ) as server:

            for index, chunk in enumerate(
                chunks,
                start=1,
            ):

                print(
                    f"[MCP] Анализ фрагмента "
                    f"{index}/{len(chunks)}"
                )

                response = await server.call_tool(
                    "generate_text",

                    {
                        "prompt": self._build_prompt(
                            material,
                            chunk,
                        ),

                        "request_id": str(uuid4()),

                        "model": self.MODEL_NAME,

                        "max_output_tokens":
                            self.MAX_OUTPUT_TOKENS,
                    },
                )

                extracted = self._parse_response(
                    response
                )

                for task in extracted:

                    key = task.content.casefold()

                    if key not in tasks:

                        tasks[key] = task

        print(
            f"[MCP] Найдено поручений: {len(tasks)}"
        )

        return list(tasks.values())
