
import asyncio

from agents.mcp import MCPServerStreamableHttp

from src.settings import AppSettings
from src.services.todoist_client import TodoistClient


class ConnectionValidationError(Exception):
    """Ошибка проверки подключения к сервису."""


class ConnectionValidator:
    """Проверка подключения к внешним сервисам."""

    TIMEOUT = 30

    async def validate_mcp(
        self,
        settings: AppSettings,
    ) -> dict:
        """Проверка подключения к MCP университета."""

        try:

            async with asyncio.timeout(self.TIMEOUT):

                async with MCPServerStreamableHttp(
                    name="Neural University MCP",
                    params={
                        "url": settings.mcp_server_url,
                        "headers": {
                            "Authorization": (
                                f"Bearer {settings.mcp_api_token}"
                            )
                        },
                    },
                ) as server:

                    tools = await server.list_tools()

                    tool_names = {
                        tool.name for tool in tools
                    }

                    if "generate_text" not in tool_names:
                        raise ConnectionValidationError(
                            "MCP не предоставил инструмент "
                            "generate_text"
                        )

                    return {
                        "status": "ok",
                        "tools_count": len(tools),
                    }

        except ConnectionValidationError:
            raise

        except Exception:
            raise ConnectionValidationError(
                "Не удалось подключиться к MCP. "
                "Проверьте URL, токен и доступность сервера."
            ) from None

    async def validate_todoist(
        self,
        settings: AppSettings,
    ) -> dict:
        """Проверка подключения к Todoist."""

        try:

            client = TodoistClient(
                api_token=settings.todoist_api_token
            )

            async with asyncio.timeout(self.TIMEOUT):

                tasks = await client.get_tasks()

            return {
                "status": "ok",
                "active_tasks": len(tasks),
            }

        except Exception:
            raise ConnectionValidationError(
                "Не удалось подключиться к Todoist. "
                "Проверьте API-токен и доступность сервиса."
            ) from None

    async def validate(
        self,
        settings: AppSettings,
    ) -> dict:
        """Проверка всех подключений."""

        settings.validate()

        mcp_result = await self.validate_mcp(
            settings
        )

        todoist_result = await self.validate_todoist(
            settings
        )

        return {
            "mcp": mcp_result,
            "todoist": todoist_result,
        }
