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

    # Redis (кэширование ролей для RBAC)
    REDIS_URL: str = field(
        default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379/0")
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

    # Админы (VK ID может быть числом или строкой — короткой ссылкой)
    ALLOWED_ADMINS: List[str] = field(
        default_factory=lambda: [
            x.strip() for x in os.getenv("VK_ADMINS", "").split(",") if x.strip()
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

    # Rate Limiting (защита от DDoS)
    RATE_LIMIT_PER_USER: int = 10  # макс. сообщений от одного пользователя
    RATE_LIMIT_USER_WINDOW: int = 60  # окно для per-user лимита (сек)
    RATE_LIMIT_GLOBAL: int = 100  # макс. сообщений глобально
    RATE_LIMIT_GLOBAL_WINDOW: int = 10  # окно для global лимита (сек)
    RATE_LIMIT_BAN_DURATION: int = 300  # длительность бана (сек)
    RATE_LIMIT_APPLY_PER_USER: int = 3  # макс. попыток подачи заявки
    RATE_LIMIT_APPLY_WINDOW: int = 60  # окно для лимита заявок (сек)

    # Логирование
    LOG_LEVEL: str = field(
        default_factory=lambda: os.getenv("LOG_LEVEL", "INFO")
    )

    @classmethod
    def load(cls) -> "Config":
        return cls()


config = Config.load()