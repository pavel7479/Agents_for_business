
import json
from uuid import uuid4

from openai import AsyncOpenAI, APIStatusError
from agents import OpenAIResponsesModel


class UniversityModelProvider:
    """Провайдер языковых моделей университета."""

    def __init__(
        self,
        api_token: str,
        base_url: str = "https://ai-api.neural-university.ru/v1",
        model_name: str = "gpt-6-luna",
    ):
        if not api_token:
            raise ValueError("Не указан токен университета")

        self._client = AsyncOpenAI(
            api_key=api_token,
            base_url=base_url,
            timeout=60.0,
            max_retries=0,
        )

        self.model_name = model_name
        self.request_number = 0

        self._original_create = (
            self._client.responses.create
        )

        self._client.responses.create = (
            self._compatible_create
        )

    @staticmethod
    def _normalize_input(messages):
        """Адаптация истории к формату API университета."""

        if not isinstance(messages, list):
            return messages

        normalized = []

        for item in messages:
            if not isinstance(item, dict):
                raise TypeError(
                    "Неизвестный формат сообщения"
                )

            item_type = item.get("type")

            if item_type == "function_call":
                normalized.append({
                    "type": "function_call",
                    "call_id": item["call_id"],
                    "name": item["name"],
                    "arguments": item["arguments"],
                })

            elif item_type == "function_call_output":
                output = item["output"]

                if not isinstance(output, str):
                    output = json.dumps(
                        output,
                        ensure_ascii=False,
                    )

                normalized.append({
                    "type": "function_call_output",
                    "call_id": item["call_id"],
                    "output": output,
                })

            elif "role" in item:
                content = item.get("content", "")

                if isinstance(content, list):
                    content = "\n".join(
                        part.get("text", "")
                        for part in content
                        if part.get("type") in (
                            "text",
                            "input_text",
                            "output_text",
                        )
                    )

                normalized.append({
                    "role": item["role"],
                    "content": content,
                })

            else:
                raise ValueError(
                    f"Неподдерживаемый тип: {item_type}"
                )

        if (
            len(normalized) == 1
            and normalized[0].get("role") == "user"
        ):
            return normalized[0]["content"]

        return normalized

    async def _compatible_create(self, **kwargs):
        """Адаптация запроса OpenAI Agents SDK."""

        self.request_number += 1
        request_number = self.request_number

        if kwargs.get("include") == []:
            kwargs.pop("include")

        if kwargs.get("tools") == []:
            kwargs.pop("tools")

        if kwargs.get("store") is False:
            kwargs.pop("store")

        kwargs["input"] = self._normalize_input(
            kwargs.get("input")
        )

        headers = dict(
            kwargs.get("extra_headers") or {}
        )

        headers["Idempotency-Key"] = str(uuid4())

        kwargs["extra_headers"] = headers

        print(f"[LLM] Запрос №{request_number}")

        try:
            response = await self._original_create(
                **kwargs
            )

            print(f"[LLM] Запрос №{request_number}: OK")

            return response

        except APIStatusError as error:
            print(
                f"[LLM] Ошибка запроса №{request_number}: "
                f"HTTP {error.status_code}"
            )
            raise

    def get_model(self) -> OpenAIResponsesModel:
        """Получение модели для OpenAI Agents SDK."""

        return OpenAIResponsesModel(
            model=self.model_name,
            openai_client=self._client,
        )

    async def close(self):
        """Закрытие HTTP-клиента."""

        await self._client.close()

    async def __aenter__(self):
        return self

    async def __aexit__(
        self,
        exc_type,
        exc_value,
        traceback,
    ):
        await self.close()
