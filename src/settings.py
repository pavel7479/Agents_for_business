
import os
import shutil
import tempfile

from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values, set_key


BASE_DIR = Path(__file__).resolve().parents[1]

DEFAULT_MCP_URL = (
    "https://ai-api.neural-university.ru/mcp"
)


@dataclass(frozen=True)
class AppSettings:
    """Настройки подключения приложения."""

    mcp_server_url: str

    mcp_api_token: str = field(
        repr=False
    )

    todoist_api_token: str = field(
        repr=False
    )

    telegram_bot_token: str = field(
        default="",
        repr=False,
    )

    def validate(self) -> None:
        """Проверка корректности настроек."""

        if self.mcp_server_url != DEFAULT_MCP_URL:
            raise ValueError(
                "Разрешён только MCP-сервер "
                "Нейроуниверситета"
            )

        self._validate_token(
            self.mcp_api_token,
            "MCP API Token",
        )

        self._validate_token(
            self.todoist_api_token,
            "Todoist API Token",
        )

        if self.telegram_bot_token:
            self._validate_token(
                self.telegram_bot_token,
                "Telegram Bot Token",
            )

    @staticmethod
    def _validate_token(
        token: str,
        name: str,
    ) -> None:

        if not token:
            raise ValueError(
                f"{name} не указан"
            )

        if any(char.isspace() for char in token):
            raise ValueError(
                f"{name} содержит недопустимые пробелы"
            )

        if any(
            ord(char) < 32 or ord(char) == 127
            for char in token
        ):
            raise ValueError(
                f"{name} содержит недопустимые символы"
            )

    def public_data(self) -> dict:
        """Данные, безопасные для передачи frontend."""

        return {
            "mcp_server_url": self.mcp_server_url,
            "mcp_token_configured": bool(
                self.mcp_api_token
            ),
            "todoist_token_configured": bool(
                self.todoist_api_token
            ),
            "telegram_token_configured": bool(
                self.telegram_bot_token
            ),
        }

    def with_updates(
        self,
        mcp_server_url: str | None = None,
        mcp_api_token: str | None = None,
        todoist_api_token: str | None = None,
        telegram_bot_token: str | None = None,
    ) -> "AppSettings":
        """Создание обновлённой конфигурации."""

        updated = AppSettings(
            mcp_server_url=(
                mcp_server_url.strip().rstrip("/")
                if mcp_server_url
                else self.mcp_server_url
            ),
            mcp_api_token=(
                mcp_api_token.strip()
                if mcp_api_token
                and mcp_api_token.strip()
                else self.mcp_api_token
            ),
            todoist_api_token=(
                todoist_api_token.strip()
                if todoist_api_token
                and todoist_api_token.strip()
                else self.todoist_api_token
            ),
            telegram_bot_token=(
                telegram_bot_token.strip()
                if telegram_bot_token
                and telegram_bot_token.strip()
                else self.telegram_bot_token
            ),
        )

        updated.validate()

        return updated


class SettingsStore:
    """Загрузка и сохранение настроек в .env."""

    def __init__(
        self,
        env_path: Path | None = None,
    ):

        self.env_path = (
            Path(env_path)
            if env_path is not None
            else BASE_DIR / ".env"
        )

    def load(self) -> AppSettings:
        """Загрузка текущих настроек."""

        values = dotenv_values(
            self.env_path,
            interpolate=False,
        )

        settings = AppSettings(
            mcp_server_url=(
                values.get("MCP_SERVER_URL")
                or os.environ.get("MCP_SERVER_URL")
                or DEFAULT_MCP_URL
            ).strip().rstrip("/"),

            mcp_api_token=(
                values.get("MCP_API_TOKEN")
                or os.environ.get("MCP_API_TOKEN")
                or ""
            ),

            todoist_api_token=(
                values.get("TODOIST_API_TOKEN")
                or os.environ.get("TODOIST_API_TOKEN")
                or ""
            ),

            telegram_bot_token=(
                values.get("TELEGRAM_BOT_TOKEN")
                or os.environ.get("TELEGRAM_BOT_TOKEN")
                or ""
            ),
        )

        settings.validate()

        return settings

    def save(
        self,
        settings: AppSettings,
    ) -> None:
        """Атомарное сохранение настроек."""

        settings.validate()

        fd, temp_name = tempfile.mkstemp(
            prefix=".env.",
            suffix=".tmp",
            dir=self.env_path.parent,
        )

        os.close(fd)

        temp_path = Path(temp_name)

        try:

            if self.env_path.exists():
                shutil.copyfile(
                    self.env_path,
                    temp_path,
                )

            values = {
                "MCP_SERVER_URL":
                    settings.mcp_server_url,

                "MCP_API_TOKEN":
                    settings.mcp_api_token,

                "TODOIST_API_TOKEN":
                    settings.todoist_api_token,

                "TELEGRAM_BOT_TOKEN":
                    settings.telegram_bot_token,
            }

            for key, value in values.items():

                success, _, _ = set_key(
                    str(temp_path),
                    key,
                    value,
                    quote_mode="always",
                    encoding="utf-8",
                )

                if not success:
                    raise OSError(
                        "Не удалось сохранить настройки"
                    )

            os.replace(
                temp_path,
                self.env_path,
            )

        finally:

            if temp_path.exists():
                temp_path.unlink()
