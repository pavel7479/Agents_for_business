import asyncio

from typing import TYPE_CHECKING

from src.services.proposed_tasks import ProposedTaskStore

if TYPE_CHECKING:
    from src.services.todoist_client import TodoistClient


class ProposedTaskError(Exception):
    """Ошибка обработки предлагаемой задачи."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class ProposedTaskService:
    """Единая логика подтверждения и отклонения поручений.

    Вызывающая сторона должна удерживать общий agent_lock
    на протяжении всей операции и передавать актуальный клиент Todoist.
    """

    def __init__(
        self,
        store: ProposedTaskStore,
        todoist_client: "TodoistClient",
    ):
        self._store = store
        self._todoist_client = todoist_client

    async def _get_task(self, task_id: str) -> dict:
        task = await asyncio.to_thread(
            self._store.get_task, task_id
        )
        if task is None:
            raise ProposedTaskError(404, "Задача не найдена")
        return task

    async def create_in_todoist(self, task_id: str) -> dict:
        task = await self._get_task(task_id)

        if task["status"] == "created":
            return {
                "success": True,
                "already_created": True,
                "task": task,
            }

        if task["status"] != "pending":
            raise ProposedTaskError(
                409, "Задача не ожидает подтверждения"
            )

        try:
            todoist_task = await self._todoist_client.create_task(
                content=task["content"],
                description=task["description"],
                due_date=task["due_date"],
                priority=task["priority"],
            )
            todoist_id = todoist_task.get("id")
            if not todoist_id:
                raise RuntimeError("Todoist не вернул ID задачи")

        except Exception as error:
            print("[TODOIST ERROR]", type(error).__name__)
            raise ProposedTaskError(
                502,
                "Создание задачи в Todoist не подтверждено. "
                "Проверьте список задач перед повторной отправкой.",
            ) from None

        try:
            updated = await asyncio.to_thread(
                self._store.mark_created, task_id, str(todoist_id)
            )
            if updated is None:
                raise RuntimeError("Не удалось обновить статус")

        except Exception as error:
            print("[DATABASE ERROR]", type(error).__name__)
            raise ProposedTaskError(
                500,
                "Задача создана в Todoist, но её локальный статус "
                "не обновлён. Не отправляйте её повторно.",
            ) from None

        return {
            "success": True,
            "already_created": False,
            "task": updated,
            "message": "Задача создана в Todoist",
        }

    async def reject(self, task_id: str) -> dict:
        task = await self._get_task(task_id)

        if task["status"] == "rejected":
            return {
                "success": True,
                "already_rejected": True,
                "task": task,
            }

        if task["status"] != "pending":
            raise ProposedTaskError(
                409, "Задача не ожидает подтверждения"
            )

        try:
            updated = await asyncio.to_thread(
                self._store.mark_rejected, task_id
            )
        except Exception as error:
            print("[DATABASE ERROR]", type(error).__name__)
            raise ProposedTaskError(
                500, "Не удалось отклонить задачу"
            ) from None

        if updated is None:
            raise ProposedTaskError(409, "Статус задачи уже изменён")

        return {
            "success": True,
            "already_rejected": False,
            "task": updated,
            "message": "Задача отклонена",
        }
