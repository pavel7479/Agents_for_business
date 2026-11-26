
import asyncio

from fastapi import APIRouter, HTTPException, Request

from src.services.proposed_tasks import ProposedTaskData
from src.services.task_extractor import TaskExtractor


router = APIRouter(
    prefix="/api/proposed-tasks",
    tags=["Proposed Tasks"],
)


@router.get("")
async def list_proposed_tasks(request: Request):

    store = request.app.state.proposed_task_store

    tasks = await asyncio.to_thread(
        store.list_tasks
    )

    return {
        "tasks": tasks,
        "count": len(tasks),
    }


@router.post("/extract/{material_id}")
async def extract_tasks(
    material_id: str,
    request: Request,
):

    state = request.app.state

    async with state.agent_lock:

        material = await asyncio.to_thread(
            state.knowledge_base.get_material,
            material_id,
        )

        if material is None:

            raise HTTPException(
                status_code=404,
                detail="Материал не найден",
            )

        try:

            extractor = TaskExtractor(
                state.settings
            )

            tasks = await extractor.extract(
                material
            )

            saved_tasks = await asyncio.to_thread(
                state.proposed_task_store.add_tasks,
                material_id,
                tasks,
            )

        except Exception as error:

            print(
                "[EXTRACTION ERROR]",
                type(error).__name__,
            )

            raise HTTPException(
                status_code=502,
                detail="Не удалось извлечь поручения",
            ) from None

    return {
        "success": True,
        "extracted_count": len(tasks),
        "saved_count": len(saved_tasks),
        "tasks": saved_tasks,
    }


@router.put("/{task_id}")
async def update_proposed_task(
    task_id: str,
    task: ProposedTaskData,
    request: Request,
):

    state = request.app.state

    async with state.agent_lock:

        store = state.proposed_task_store

        existing = await asyncio.to_thread(
            store.get_task,
            task_id,
        )

        if existing is None:

            raise HTTPException(
                status_code=404,
                detail="Задача не найдена",
            )

        if existing["status"] != "pending":

            raise HTTPException(
                status_code=409,
                detail="Задача уже отправлена в Todoist",
            )

        updated = await asyncio.to_thread(
            store.update_task,
            task_id,
            task,
        )

        if updated is None:

            raise HTTPException(
                status_code=409,
                detail="Не удалось обновить задачу",
            )

    return {
        "success": True,
        "task": updated,
    }


@router.post("/{task_id}/create")
async def create_in_todoist(
    task_id: str,
    request: Request,
):

    state = request.app.state

    async with state.agent_lock:

        store = state.proposed_task_store

        task = await asyncio.to_thread(
            store.get_task,
            task_id,
        )

        if task is None:

            raise HTTPException(
                status_code=404,
                detail="Задача не найдена",
            )

        if task["status"] == "created":

            return {
                "success": True,
                "already_created": True,
                "task": task,
            }

        try:

            todoist_task = await (
                state.todoist_client.create_task(
                    content=task["content"],
                    description=task["description"],
                    due_date=task["due_date"],
                    priority=task["priority"],
                )
            )

            todoist_id = todoist_task.get("id")

            if not todoist_id:

                raise RuntimeError(
                    "Todoist не вернул ID задачи"
                )

        except Exception as error:

            print(
                "[TODOIST ERROR]",
                type(error).__name__,
            )

            raise HTTPException(
                status_code=502,
                detail=(
                    "Создание задачи в Todoist "
                    "не подтверждено. "
                    "Проверьте список задач "
                    "перед повторной отправкой."
                ),
            ) from None

        try:

            updated = await asyncio.to_thread(
                store.mark_created,
                task_id,
                str(todoist_id),
            )

            if updated is None:

                raise RuntimeError(
                    "Не удалось обновить статус"
                )

        except Exception as error:

            print(
                "[DATABASE ERROR]",
                type(error).__name__,
            )

            raise HTTPException(
                status_code=500,
                detail=(
                    "Задача создана в Todoist, "
                    "но её локальный статус "
                    "не обновлён. "
                    "Не отправляйте её повторно."
                ),
            ) from None

    return {
        "success": True,
        "already_created": False,
        "task": updated,
        "message": "Задача создана в Todoist",
    }
