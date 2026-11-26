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

from src.materials_api import router as materials_router
from src.proposed_tasks_api import router as proposed_tasks_router

from src.supervisor_assistant import SupervisorAssistant


BASE_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = BASE_DIR / "frontend"

MODEL_NAME = "gpt-6-luna"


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


# ==========================================
# Инициализация приложения
# ==========================================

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

    app.state.sessions = {}
    app.state.agent_lock = asyncio.Lock()

    print("AI Assistant API запущен")

    print(
        f"База знаний: {knowledge_base.db_path}"
    )

    try:

        yield

    finally:

        app.state.sessions.clear()

        await app.state.model_provider.close()

        print("AI Assistant API остановлен")


app = FastAPI(
    title="Todoist AI Assistant",
    description=(
        "AI-агент для управления задачами, "
        "документами и совещаниями"
    ),
    version="2.0.0",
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

        if updated_settings == current_settings:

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

        app.state.settings = updated_settings

        app.state.todoist_client = new_client

        app.state.model_provider = new_provider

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
