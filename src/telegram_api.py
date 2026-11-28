import asyncio

from fastapi import APIRouter, HTTPException, Query, Request


router = APIRouter(
    prefix="/api/telegram",
    tags=["Telegram"],
)


@router.get("/groups")
async def list_groups(request: Request):
    """Получение списка сохранённых групп Telegram."""

    store = request.app.state.telegram_store

    groups = await asyncio.to_thread(store.list_groups)
    groups = [group for group in groups if group["chat_id"] < 0]

    return {
        "groups": groups,
        "count": len(groups),
    }


@router.get("/groups/{chat_id}/messages")
async def list_messages(
    chat_id: int,
    request: Request,
    limit: int = Query(default=50, ge=1, le=500),
):
    """Получение последних сообщений выбранной группы."""

    store = request.app.state.telegram_store

    groups = await asyncio.to_thread(store.list_groups)

    if chat_id >= 0 or not any(
        group["chat_id"] == chat_id for group in groups
    ):
        raise HTTPException(
            status_code=404,
            detail="Группа Telegram не найдена",
        )

    messages = await asyncio.to_thread(
        store.list_messages,
        chat_id,
        limit,
    )

    # Идентификатор бота — числовая часть токена, секрет не передаётся.
    token = request.app.state.settings.telegram_bot_token
    prefix, separator, _ = token.partition(":")
    bot_id = prefix if separator and prefix.isascii() and prefix.isdigit() else None

    return {
        "bot_id": bot_id,
        "chat_id": chat_id,
        "messages": messages,
        "count": len(messages),
    }
