"""
Вспомогательные утилиты для VK бота.
Принцип: идемпотентность — безопасная обработка повторных операций.
"""
import re
import hashlib
import logging
from typing import Optional, Callable, Awaitable

logger = logging.getLogger(__name__)


def sanitize_text(text: str) -> str:
    """
    Очищает текст от лишних пробелов и нежелательных символов.
    """
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_command(text: str, prefix: str = "/") -> Optional[tuple[str, str]]:
    """
    Извлекает команду и аргументы из текста сообщения.
    Возвращает (команда, аргументы) или None, если команда не найдена.
    """
    if not text or not text.startswith(prefix):
        return None

    parts = text[len(prefix):].split(maxsplit=1)
    if not parts:
        return None

    command = parts[0].lower()
    args = parts[1] if len(parts) > 1 else ""
    return command, args


def is_idempotent_key(event_id: int, user_id: int) -> str:
    """
    Генерирует ключ идемпотентности для события.
    Используется для защиты от повторной обработки одного и того же события.
    """
    key = f"{event_id}:{user_id}"
    return hashlib.sha256(key.encode()).hexdigest()


class AsyncRetry:
    """
    Декоратор для асинхронного повторения операций при сбоях.
    Реализует принцип отказоустойчивости (изоляция сбоев).
    """

    def __init__(
        self,
        max_retries: int = 3,
        delay: float = 1.0,
        backoff: float = 2.0,
        exceptions: tuple = (Exception,),
    ):
        self.max_retries = max_retries
        self.delay = delay
        self.backoff = backoff
        self.exceptions = exceptions

    def __call__(self, func: Callable[..., Awaitable]):
        async def wrapper(*args, **kwargs):
            import asyncio

            last_exception = None
            current_delay = self.delay

            for attempt in range(self.max_retries + 1):
                try:
                    return await func(*args, **kwargs)
                except self.exceptions as e:
                    last_exception = e
                    if attempt < self.max_retries:
                        logger.warning(
                            "Retry %d/%d for %s: %s",
                            attempt + 1,
                            self.max_retries,
                            func.__name__,
                            e,
                        )
                        await asyncio.sleep(current_delay)
                        current_delay *= self.backoff
                    else:
                        logger.error(
                            "All retries exhausted for %s: %s",
                            func.__name__,
                            e,
                        )

            if last_exception:
                raise last_exception

        return wrapper
