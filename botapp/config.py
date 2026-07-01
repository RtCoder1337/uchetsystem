"""
Конфигурация VK бота.
Вынесена в отдельный модуль для удобства управления.
Принцип: единый источник истины для всех настроек.
"""
import os
from dataclasses import dataclass, field
from typing import List
from dotenv import load_dotenv
load_dotenv()

@dataclass
class Config:
    """Конфигурация приложения."""

    # VK Group credentials
    VK_GROUP_TOKEN: str = field(
        default_factory=lambda: os.getenv("VK_GROUP_TOKEN", "")
    )
    VK_GROUP_ID: int = field(
        default_factory=lambda: int(os.getenv("VK_GROUP_ID", "0"))
    )

    # API versions
    VK_API_VERSION: str = "5.199"
    MYSKLAD_API_VERSION: str = "1.2"

    # PostgreSQL (async)
    DATABASE_URL: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL",
            "postgresql+asyncpg://postgres:postgres@localhost:5432/vkbotsmeta"
        )
    )
    DATABASE_URL_SYNC: str = field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL_SYNC",
            "postgresql://postgres:postgres@localhost:5432/vkbotsmeta"
        )
    )

    # MoySklad credentials (опционально)
    MYSKLAD_LOGIN: str = field(
        default_factory=lambda: os.getenv("MYSKLAD_LOGIN", "")
    )
    MYSKLAD_PASSWORD: str = field(
        default_factory=lambda: os.getenv("MYSKLAD_PASSWORD", "")
    )

    # Настройки асинхронной очереди (обратное давление / backpressure)
    QUEUE_MAX_SIZE: int = 100
    QUEUE_TIMEOUT: float = 30.0

    # LongPoll
    LONGPOLL_WAIT: int = 25
    LONGPOLL_MODE: int = 10

    # Команды
    COMMAND_PREFIX: str = "/"

    # Админы
    ALLOWED_ADMINS: List[int] = field(
        default_factory=lambda: [
            int(x) for x in os.getenv("VK_ADMINS", "").split(",") if x
        ]
    )

    # Роли (RBAC)
    ROLE_ADMIN: str = "admin"
    ROLE_SUPERVISOR: str = "supervisor"
    ROLE_SELLER: str = "seller"

    # Статусы смены
    SHIFT_STATUS_OPEN: str = "open"
    SHIFT_STATUS_CLOSED: str = "closed"

    # Загрузка документов
    UPLOAD_DIR: str = field(
        default_factory=lambda: os.getenv("UPLOAD_DIR", "./uploads")
    )
    MAX_FILE_SIZE_MB: int = 10

    # Логирование
    LOG_LEVEL: str = field(
        default_factory=lambda: os.getenv("LOG_LEVEL", "INFO")
    )

    @classmethod
    def load(cls) -> "Config":
        return cls()


config = Config.load()