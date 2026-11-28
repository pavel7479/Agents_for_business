import asyncio

from fastapi import APIRouter, HTTPException, Request

from src.services.proposed_tasks import ProposedTaskData
from src.services.task_extractor import TaskExtractor
from src.services.proposed_task_service import (
    ProposedTaskService,
    ProposedTaskError,
)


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
                detail="Задача не ожидает подтверждения",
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
async def create_in_todoist(task_id: str, request: Request):

    state = request.app.state

    async with state.agent_lock:
        service = ProposedTaskService(
            store=state.proposed_task_store,
            todoist_client=state.todoist_client,
        )
        try:
            return await service.create_in_todoist(task_id)
        except ProposedTaskError as error:
            raise HTTPException(
                status_code=error.status_code,
                detail=str(error),
            ) from None


@router.post("/{task_id}/reject")
async def reject_proposed_task(task_id: str, request: Request):

    state = request.app.state

    async with state.agent_lock:
        service = ProposedTaskService(
            store=state.proposed_task_store,
            todoist_client=state.todoist_client,
        )
        try:
            return await service.reject(task_id)
        except ProposedTaskError as error:
            raise HTTPException(
                status_code=error.status_code,
                detail=str(error),
            ) from None
