
import asyncio
import json

from typing import Literal

from agents import function_tool

from src.services.todoist_client import TodoistClient


class TodoistTools:
    """Инструменты AI-агента для работы с Todoist."""

    def __init__(self, client: TodoistClient):
        self._client = client

    @staticmethod
    def _format_task(
        task: dict,
        status: str = "active",
    ) -> dict:

        result = {
            "id": task["id"],
            "content": task["content"],
            "description": task.get(
                "description", ""
            ),
            "due_date": (
                task.get("due") or {}
            ).get("date"),
            "priority": task["priority"],
            "status": status,
        }

        if status == "completed":
            result["completed_at"] = (
                task.get("completed_at")
            )

        return result
        
    @staticmethod
    def _to_json(data) -> str:

        return json.dumps(
            data,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    async def _get_tasks(
        self,
        status: str,
    ) -> list[dict]:

        active_tasks = []
        completed_tasks = []

        if status == "all":

            active_tasks, completed_tasks = (
                await asyncio.gather(
                    self._client.get_tasks(),
                    self._client.get_completed_tasks(
                        days=30
                    ),
                )
            )

        elif status == "active":

            active_tasks = (
                await self._client.get_tasks()
            )

        elif status == "completed":

            completed_tasks = (
                await self._client.get_completed_tasks(
                    days=30
                )
            )

        else:
            raise ValueError(
                "Неизвестный статус задачи"
            )

        tasks = {}

        for task in completed_tasks:

            if task.get("is_deleted"):
                continue

            formatted = self._format_task(
                task,
                status="completed",
            )

            existing = tasks.get(task["id"])

            if (
                existing is None
                or (formatted["completed_at"] or "")
                > (existing["completed_at"] or "")
            ):
                tasks[task["id"]] = formatted

        for task in active_tasks:

            tasks[task["id"]] = self._format_task(
                task,
                status="active",
            )

        return list(tasks.values())

    def get_tools(self) -> list:

        @function_tool
        async def get_tasks(
            status: Literal[
                "active",
                "completed",
                "all",
            ] = "active",
        ) -> str:
            """Получить задачи Todoist.

            Args:
                status: active — активные задачи,
                    completed — выполненные за 30 дней,
                    all — активные и выполненные.
            """

            print(f"[TOOL] get_tasks: {status}")

            tasks = await self._get_tasks(status)

            return self._to_json(tasks)

        @function_tool
        async def create_task(
            content: str,
            description: str = "",
            due_date: str | None = None,
            priority: int = 1,
        ) -> str:
            """Создать новую задачу.

            Args:
                content: Название задачи.
                description: Описание задачи.
                due_date: Срок в формате YYYY-MM-DD.
                priority: 1 обычный, 2 средний,
                    3 высокий, 4 максимальный.
            """

            print("[TOOL] create_task")

            task = await self._client.create_task(
                content=content,
                description=description,
                due_date=due_date,
                priority=priority,
            )

            return self._to_json({
                "success": True,
                "action": "created",
                "task": self._format_task(task),
            })

        @function_tool
        async def update_task(
            task_id: str,
            content: str | None = None,
            description: str | None = None,
            due_date: str | None = None,
            priority: int | None = None,
        ) -> str:
            """Изменить существующую задачу.

            Args:
                task_id: Реальный ID задачи.
                content: Новое название или null.
                description: Новое описание или null.
                due_date: Новый срок YYYY-MM-DD или null.
                priority: Новый приоритет 1-4 или null.
            """

            print("[TOOL] update_task")

            task = await self._client.update_task(
                task_id=task_id,
                content=content,
                description=description,
                due_date=due_date,
                priority=priority,
            )

            return self._to_json({
                "success": True,
                "action": "updated",
                "task": self._format_task(task),
            })

        @function_tool
        async def manage_task(
            task_id: str,
            action: Literal[
                "complete",
                "reopen",
                "delete",
            ],
        ) -> str:
            """Управление состоянием задачи.

            Args:
                task_id: Реальный ID задачи из Todoist.
                action: complete — завершить,
                    reopen — открыть повторно,
                    delete — удалить.
            """

            print(f"[TOOL] manage_task: {action}")

            if action == "complete":

                await self._client.complete_task(
                    task_id
                )

            elif action == "reopen":

                await self._client.reopen_task(
                    task_id
                )

            elif action == "delete":

                await self._client.delete_task(
                    task_id
                )

            else:
                raise ValueError(
                    "Неизвестное действие"
                )

            return self._to_json({
                "success": True,
                "action": action,
                "task_id": task_id,
            })

        return [
            get_tasks,
            create_task,
            update_task,
            manage_task,
        ]
