
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx


class TodoistClient:
    """Асинхронный клиент Todoist API v1."""

    BASE_URL = "https://api.todoist.com/api/v1"

    def __init__(self, api_token: str):

        if not api_token:
            raise ValueError("Todoist API Token не указан")

        self._headers = {
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
        }

    async def _request(
        self,
        method: str,
        endpoint: str,
        **kwargs: Any,
    ) -> Any:

        url = f"{self.BASE_URL}/{endpoint.lstrip('/')}"

        async with httpx.AsyncClient(
            timeout=30.0,
            headers=self._headers,
        ) as client:

            response = await client.request(
                method,
                url,
                **kwargs,
            )

            response.raise_for_status()

            if not response.content:
                return None

            return response.json()

    async def get_tasks(self) -> list[dict]:
        """Получение всех активных задач."""

        tasks = []
        params = {"limit": 50}

        while True:

            data = await self._request(
                "GET",
                "/tasks",
                params=params,
            )

            tasks.extend(data["results"])

            cursor = data.get("next_cursor")

            if not cursor:
                break

            params["cursor"] = cursor

        return tasks

    async def get_completed_tasks(
        self,
        days: int = 30,
    ) -> list[dict]:
        """Получение выполненных задач за указанный период."""

        if not 1 <= days <= 60:
            raise ValueError(
                "Период должен составлять от 1 до 60 дней"
            )

        now = datetime.now(timezone.utc)
        since = now - timedelta(days=days)

        params = {
            "since": since.strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "until": now.strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "limit": 50,
        }

        tasks = []

        while True:

            data = await self._request(
                "GET",
                "/tasks/completed/by_completion_date",
                params=params,
            )

            tasks.extend(data["items"])

            cursor = data.get("next_cursor")

            if not cursor:
                break

            params["cursor"] = cursor

        return tasks

    async def get_task(
        self,
        task_id: str,
    ) -> dict:
        """Получение задачи по идентификатору."""

        return await self._request(
            "GET",
            f"/tasks/{task_id}",
        )

    @staticmethod
    def _validate_priority(priority: int) -> None:

        if priority not in (1, 2, 3, 4):
            raise ValueError(
                "Приоритет должен быть от 1 до 4"
            )

    async def create_task(
        self,
        content: str,
        description: str = "",
        due_date: str | None = None,
        priority: int = 1,
    ) -> dict:
        """Создание новой задачи."""

        if not content.strip():
            raise ValueError(
                "Название задачи не может быть пустым"
            )

        self._validate_priority(priority)

        payload = {
            "content": content,
            "description": description,
            "priority": priority,
        }

        if due_date is not None:
            payload["due_date"] = due_date

        return await self._request(
            "POST",
            "/tasks",
            json=payload,
        )

    async def update_task(
        self,
        task_id: str,
        content: str | None = None,
        description: str | None = None,
        due_date: str | None = None,
        priority: int | None = None,
    ) -> dict:
        """Обновление существующей задачи."""

        payload = {}

        if content is not None:

            if not content.strip():
                raise ValueError(
                    "Название задачи не может быть пустым"
                )

            payload["content"] = content

        if description is not None:
            payload["description"] = description

        if due_date is not None:
            payload["due_date"] = due_date

        if priority is not None:

            self._validate_priority(priority)

            payload["priority"] = priority

        if not payload:
            return await self.get_task(task_id)

        return await self._request(
            "POST",
            f"/tasks/{task_id}",
            json=payload,
        )

    async def complete_task(
        self,
        task_id: str,
    ) -> None:
        """Завершение задачи."""

        await self._request(
            "POST",
            f"/tasks/{task_id}/close",
        )

    async def reopen_task(
        self,
        task_id: str,
    ) -> None:
        """Повторное открытие задачи."""

        await self._request(
            "POST",
            f"/tasks/{task_id}/reopen",
        )

    async def delete_task(
        self,
        task_id: str,
    ) -> None:
        """Удаление задачи."""

        await self._request(
            "DELETE",
            f"/tasks/{task_id}",
        )
