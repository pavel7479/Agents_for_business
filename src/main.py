import asyncio

from contextlib import asynccontextmanager
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import (
    request_validation_exception_handler,
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from pydantic import BaseModel, Field, SecretStr
from agents import set_tracing_disabled
from aiogram import Bot

from src.settings import SettingsStore

from src.providers.university_model_provider import (
    UniversityModelProvider,
)

from src.services.todoist_client import TodoistClient

from src.services.connection_validator import (
    ConnectionValidator,
    ConnectionValidationError,
)

from src.services.knowledge_base import KnowledgeBase
from src.services.proposed_tasks import ProposedTaskStore
from src.services.proposed_task_service import (
    ProposedTaskService,
    ProposedTaskError,
)
from src.services.telegram_store import TelegramStore
from src.services.telegram_bot_service import TelegramBotService
from src.services.telegram_task_service import TelegramTaskService

from src.materials_api import router as materials_router
from src.proposed_tasks_api import router as proposed_tasks_router
from src.telegram_api import router as telegram_router

from src.supervisor_assistant import SupervisorAssistant
from src.todoist_assistant import TodoistAssistant


BASE_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = BASE_DIR / "frontend"

MODEL_NAME = "gpt-6-luna"

# Разрешённая тестовая группа Telegram.
TELEGRAM_ALLOWED_CHAT_ID = -5565620992
TELEGRAM_ALLOWED_USER_ID = 5944123526


# ==========================================
# Модели запросов
# ==========================================

class ChatRequest(BaseModel):

    session_id: UUID

    message: str = Field(
        min_length=1,
        max_length=1000,
    )


class SessionRequest(BaseModel):

    session_id: UUID


class SettingsRequest(BaseModel):

    mcp_server_url: str | None = Field(
        default=None,
        max_length=500,
    )

    mcp_api_token: SecretStr | None = None

    todoist_api_token: SecretStr | None = None

    telegram_bot_token: SecretStr | None = None


# ==========================================
# Инициализация приложения
# ==========================================

async def run_telegram_service(service: TelegramBotService):
    """Фоновое получение сообщений без вывода секретов."""

    try:
        await service.run()
    except Exception as error:
        print("[TELEGRAM ERROR]", type(error).__name__)


async def handle_telegram_task_action(
    app: FastAPI,
    action: str,
    task_id: str,
) -> dict:
    """Обработка кнопок через общий сервис подтверждения."""

    state = app.state

    # Настройки могут останавливать polling, удерживая agent_lock.
    # Не ждём занятую блокировку внутри обработчика Telegram:
    # иначе остановка polling и обработчик будут ждать друг друга.
    if state.agent_lock.locked():
        raise ProposedTaskError(
            409,
            "Ассистент занят. Повторите нажатие позже.",
        )

    async with state.agent_lock:
        task = await asyncio.to_thread(
            state.proposed_task_store.get_task, task_id
        )
        if task is None or task["source_kind"] != "telegram":
            raise ProposedTaskError(404, "Поручение Telegram не найдено")

        service = ProposedTaskService(
            store=state.proposed_task_store,
            todoist_client=state.todoist_client,
        )

        if action == "create":
            return await service.create_in_todoist(task_id)
        if action == "reject":
            return await service.reject(task_id)

        raise ProposedTaskError(400, "Неизвестное действие")


async def handle_telegram_direct_request(app: FastAPI, text: str) -> str:
    """Выполнение явного запроса владельца через существующего агента."""
    state = app.state
    # Не ждём lock, пока обновление настроек может останавливать polling.
    if state.agent_lock.locked():
        raise ProposedTaskError(409, "Ассистент занят. Повторите запрос позже.")

    async with state.agent_lock:
        assistant = TodoistAssistant(
            model_provider=state.model_provider,
            todoist_client=state.todoist_client,
        )
        result = await assistant.run(text)
        answer = str(result.final_output or "").strip()
        if not answer:
            raise RuntimeError("Агент вернул пустой ответ")
        return answer


def start_telegram(app: FastAPI):
    """Запуск polling при наличии токена."""

    app.state.telegram_bot_service = None
    app.state.telegram_polling_task = None

    token = app.state.settings.telegram_bot_token

    if not token:
        return

    async def on_task_action(action: str, task_id: str) -> dict:
        return await handle_telegram_task_action(app, action, task_id)

    async def on_new_message(message: dict) -> list[dict]:
        # TaskExtractor использует собственное MCP-подключение и снимок
        # настроек. Общий agent_lock здесь не нужен: не блокируем остановку
        # polling при изменении настроек.
        settings = app.state.settings
        return await app.state.telegram_task_service.process_message(
            message, settings
        )

    async def on_direct_request(text: str) -> str:
        return await handle_telegram_direct_request(app, text)

    service = TelegramBotService(
        token=token,
        store=app.state.telegram_store,
        allowed_chat_id=TELEGRAM_ALLOWED_CHAT_ID,
        allowed_user_id=TELEGRAM_ALLOWED_USER_ID,
        on_task_action=on_task_action,
        on_new_message=on_new_message,
        on_direct_request=on_direct_request,
    )

    app.state.telegram_bot_service = service
    app.state.telegram_polling_task = asyncio.create_task(
        run_telegram_service(service)
    )


async def stop_telegram(app: FastAPI):
    """Остановка polling перед завершением или сменой токена."""

    task = app.state.telegram_polling_task
    service = app.state.telegram_bot_service

    if task is not None:
        if not task.done():
            try:
                await asyncio.wait_for(service.stop(), timeout=10)
            except Exception as error:
                # Polling мог ещё не начаться или не успеть остановиться.
                print("[TELEGRAM STOP]", type(error).__name__)
                task.cancel()

        await asyncio.gather(task, return_exceptions=True)

    app.state.telegram_polling_task = None
    app.state.telegram_bot_service = None


async def validate_telegram(token: str) -> dict:
    """Проверка токена и возможности получать сообщения через polling."""

    if not token:
        return {"configured": False}

    try:
        async with asyncio.timeout(15):
            async with Bot(token=token) as bot:
                me = await bot.get_me()
                webhook = await bot.get_webhook_info()
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Не удалось проверить подключение к Telegram",
        ) from None

    if webhook.url:
        raise HTTPException(
            status_code=400,
            detail="У бота активен webhook. Для приложения требуется polling.",
        )

    return {
        "configured": True,
        "username": me.username,
        "can_read_all_group_messages": bool(me.can_read_all_group_messages),
    }


@asynccontextmanager
async def lifespan(app: FastAPI):

    set_tracing_disabled(True)

    settings_store = SettingsStore()

    settings = settings_store.load()

    todoist_client = TodoistClient(
        api_token=settings.todoist_api_token,
    )

    # Единая база знаний.

    knowledge_base = KnowledgeBase()

    proposed_task_store = ProposedTaskStore(knowledge_base.db_path)

    provider = UniversityModelProvider(
        api_token=settings.mcp_api_token,
        model_name=MODEL_NAME,
    )

    app.state.settings_store = settings_store
    app.state.settings = settings

    app.state.connection_validator = (
        ConnectionValidator()
    )

    app.state.todoist_client = todoist_client
    app.state.model_provider = provider

    app.state.knowledge_base = knowledge_base
    app.state.proposed_task_store = proposed_task_store
    app.state.telegram_store = TelegramStore(knowledge_base.db_path)
    app.state.telegram_task_service = TelegramTaskService(
        knowledge_base=knowledge_base,
        proposed_task_store=proposed_task_store,
    )

    app.state.sessions = {}
    app.state.agent_lock = asyncio.Lock()

    print("AI Assistant API запущен")

    print(
        f"База знаний: {knowledge_base.db_path}"
    )

    start_telegram(app)

    try:

        yield

    finally:

        await stop_telegram(app)

        app.state.sessions.clear()

        await app.state.model_provider.close()

        print("AI Assistant API остановлен")


app = FastAPI(
    title="Todoist AI Assistant",
    description=(
        "AI-агент для управления задачами, "
        "документами, совещаниями и Telegram"
    ),
    version="3.0.0",
    lifespan=lifespan,
)


app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[
        "127.0.0.1",
        "localhost",
    ],
)


# ==========================================
# Подключение API документов и совещаний
# ==========================================

app.include_router(materials_router)
app.include_router(proposed_tasks_router)
app.include_router(telegram_router)


# ==========================================
# Безопасная обработка ошибок валидации
# ==========================================

@app.exception_handler(RequestValidationError)
async def validation_error_handler(
    request: Request,
    error: RequestValidationError,
):

    if request.url.path == "/api/settings":

        return JSONResponse(
            status_code=422,
            content={
                "detail": (
                    "Некорректный формат настроек"
                )
            },
            headers={
                "Cache-Control": "no-store",
            },
        )

    return await request_validation_exception_handler(
        request,
        error,
    )


# ==========================================
# Подключение frontend
# ==========================================

app.mount(
    "/static",
    StaticFiles(directory=str(FRONTEND_DIR)),
    name="static",
)


@app.get("/", include_in_schema=False)
async def index():

    return FileResponse(
        FRONTEND_DIR / "index.html"
    )


# ==========================================
# Проверка состояния сервера
# ==========================================

@app.get("/api/health")
async def health():

    return {
        "status": "ok",
        "model": MODEL_NAME,
    }


# ==========================================
# Форматирование задач
# ==========================================

def format_task(
    task: dict,
    status: str,
) -> dict:

    return {
        "id": task["id"],

        "content": task["content"],

        "description": task.get(
            "description",
            "",
        ),

        "due_date": (
            task.get("due") or {}
        ).get("date"),

        "priority": task["priority"],

        "status": status,

        "completed_at": (
            task.get("completed_at")
            if status == "completed"
            else None
        ),
    }


# ==========================================
# Получение задач Todoist
# ==========================================

@app.get("/api/tasks")
async def get_tasks():

    try:

        client = app.state.todoist_client

        active_tasks, completed_tasks = (
            await asyncio.gather(
                client.get_tasks(),
                client.get_completed_tasks(days=30),
            )
        )

        tasks = {}

        for task in completed_tasks:

            if task.get("is_deleted"):
                continue

            task_id = task["id"]

            formatted = format_task(
                task,
                status="completed",
            )

            existing = tasks.get(task_id)

            if (
                existing is None
                or (formatted["completed_at"] or "")
                > (existing["completed_at"] or "")
            ):
                tasks[task_id] = formatted

        for task in active_tasks:

            tasks[task["id"]] = format_task(
                task,
                status="active",
            )

        result = list(tasks.values())

        return {
            "tasks": result,

            "active_count": sum(
                task["status"] == "active"
                for task in result
            ),

            "completed_count": sum(
                task["status"] == "completed"
                for task in result
            ),
        }

    except Exception as error:

        print(
            f"[ERROR] {type(error).__name__}"
        )

        raise HTTPException(
            status_code=502,
            detail="Не удалось получить задачи Todoist",
        ) from error


# ==========================================
# Общение с AI-агентом
# ==========================================

@app.post("/api/chat")
async def chat(request: ChatRequest):

    if not request.message.strip():

        raise HTTPException(
            status_code=400,
            detail="Сообщение не может быть пустым",
        )

    async with app.state.agent_lock:

        sessions = app.state.sessions

        if request.session_id not in sessions:

            sessions[request.session_id] = (
                SupervisorAssistant(
                    model_provider=(
                        app.state.model_provider
                    ),
                    todoist_client=(
                        app.state.todoist_client
                    ),
                    knowledge_base=(
                        app.state.knowledge_base
                    ),
                    telegram_store=app.state.telegram_store,
                    bot_service=app.state.telegram_bot_service,
                )
            )

        assistant = sessions[request.session_id]

        try:

            result = await assistant.run(
                request.message
            )

            usage = result.context_wrapper.usage

            return {
                "answer": str(
                    result.final_output
                ),

                "usage": {
                    "requests": usage.requests,
                    "input_tokens": usage.input_tokens,
                    "output_tokens": usage.output_tokens,
                    "total_tokens": usage.total_tokens,
                },
            }

        except Exception as error:

            print(
                f"[ERROR] {type(error).__name__}"
            )

            raise HTTPException(
                status_code=502,
                detail=(
                    "Ошибка выполнения запроса AI-агента. "
                    "Проверьте состояние задач перед повтором."
                ),
            ) from error


# ==========================================
# Очистка истории диалога
# ==========================================

@app.post("/api/chat/reset")
async def reset_chat(request: SessionRequest):

    async with app.state.agent_lock:

        app.state.sessions.pop(
            request.session_id,
            None,
        )

    return {
        "success": True
    }


# ==========================================
# Получение настроек
# ==========================================

@app.get("/api/settings")
async def get_settings(response: Response):

    response.headers["Cache-Control"] = "no-store"

    return app.state.settings.public_data()


# ==========================================
# Сохранение настроек
# ==========================================

@app.put("/api/settings")
async def update_settings(
    request: SettingsRequest,
    response: Response,
):

    response.headers["Cache-Control"] = "no-store"

    async with app.state.agent_lock:

        current_settings = app.state.settings

        # 1. Формируем новую конфигурацию.

        try:

            updated_settings = (
                current_settings.with_updates(

                    mcp_server_url=(
                        request.mcp_server_url
                    ),

                    mcp_api_token=(
                        request.mcp_api_token
                        .get_secret_value()
                        if request.mcp_api_token
                        is not None
                        else None
                    ),

                    todoist_api_token=(
                        request.todoist_api_token
                        .get_secret_value()
                        if request.todoist_api_token
                        is not None
                        else None
                    ),
                    telegram_bot_token=(
                        request.telegram_bot_token
                        .get_secret_value()
                        if request.telegram_bot_token is not None
                        else None
                    ),
                )
            )

        except ValueError as error:

            raise HTTPException(
                status_code=400,
                detail=str(error),
            ) from None

        # 2. Проверяем подключения.

        try:

            connections = (
                await app.state.connection_validator
                .validate(updated_settings)
            )

        except ConnectionValidationError as error:

            raise HTTPException(
                status_code=400,
                detail=str(error),
            ) from None

        connections["telegram"] = await validate_telegram(
            updated_settings.telegram_bot_token
        )

        telegram_task = app.state.telegram_polling_task
        telegram_restart = (
            updated_settings.telegram_bot_token
            != current_settings.telegram_bot_token
            or (
                bool(updated_settings.telegram_bot_token)
                and (telegram_task is None or telegram_task.done())
            )
        )

        if updated_settings == current_settings:

            if telegram_restart:
                await stop_telegram(app)
                start_telegram(app)
                app.state.sessions.clear()

            return {
                "success": True,

                "changed": False,

                "message": (
                    "Подключения успешно проверены. "
                    "Настройки не изменились."
                ),

                "settings": (
                    current_settings.public_data()
                ),

                "connections": connections,
            }

        # 3. Создаём новые компоненты.

        new_provider = None

        try:

            new_client = TodoistClient(
                api_token=(
                    updated_settings.todoist_api_token
                ),
            )

            new_provider = UniversityModelProvider(
                api_token=(
                    updated_settings.mcp_api_token
                ),
                model_name=MODEL_NAME,
            )

            # 4. Сохраняем настройки.

            app.state.settings_store.save(
                updated_settings
            )

        except Exception as error:

            if new_provider is not None:

                try:

                    await new_provider.close()

                except Exception:

                    pass

            print(
                "[SETTINGS ERROR] "
                f"{type(error).__name__}"
            )

            raise HTTPException(
                status_code=500,
                detail=(
                    "Не удалось сохранить настройки"
                ),
            ) from None

        # 5. Применяем новые настройки.

        old_provider = app.state.model_provider

        if telegram_restart:
            await stop_telegram(app)

        app.state.settings = updated_settings

        app.state.todoist_client = new_client

        app.state.model_provider = new_provider

        if telegram_restart:
            start_telegram(app)

        app.state.sessions.clear()

        # 6. Закрываем старое подключение.

        try:

            await old_provider.close()

        except Exception:

            print(
                "[WARNING] "
                "Ошибка закрытия старого подключения"
            )

        print(
            "[SETTINGS] Настройки успешно обновлены"
        )

        return {
            "success": True,

            "changed": True,

            "message": (
                "Настройки сохранены и применены"
            ),

            "settings": (
                updated_settings.public_data()
            ),

            "connections": connections,
        }
