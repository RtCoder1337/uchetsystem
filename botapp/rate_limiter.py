"""
Rate Limiter для защиты от DDoS атак.
In-memory реализация (без изменения БД) на основе sliding window алгоритма.

Алгоритмы:
1. Sliding Window — для per-user и global лимитов
2. Ban-list — временная блокировка пользователей при превышении лимита

Принципы:
- Идемпотентность: повторные запросы в пределах окна учитываются
- Изоляция: один пользователь не влияет на лимиты другого
- Отказоустойчивость: in-memory хранилище сбрасывается при перезапуске
"""
import time
import logging
from collections import defaultdict, deque
from typing import Optional

from .config import config

logger = logging.getLogger(__name__)


class RateLimiter:
    """
    In-memory rate limiter с sliding window и бан-листом.

    Использует deque для хранения временных меток запросов.
    При превышении лимита пользователь временно блокируется.
    """

    def __init__(self):
        # Per-user: {user_id: deque[timestamps]}
        self._user_requests: dict[int, deque] = defaultdict(deque)
        # Global: deque[timestamps]
        self._global_requests: deque = deque()
        # Apply (заявки): {user_id: deque[timestamps]}
        self._apply_requests: dict[int, deque] = defaultdict(deque)
        # Ban-list: {user_id: ban_until_timestamp}
        self._banned: dict[int, float] = {}

    def _cleanup_user_window(self, user_id: int, window: int) -> None:
        """Удаляет устаревшие метки из окна пользователя."""
        now = time.monotonic()
        cutoff = now - window
        user_deque = self._user_requests[user_id]
        while user_deque and user_deque[0] < cutoff:
            user_deque.popleft()

    def _cleanup_global_window(self, window: int) -> None:
        """Удаляет устаревшие метки из глобального окна."""
        now = time.monotonic()
        cutoff = now - window
        while self._global_requests and self._global_requests[0] < cutoff:
            self._global_requests.popleft()

    def _cleanup_apply_window(self, user_id: int, window: int) -> None:
        """Удаляет устаревшие метки из окна заявок пользователя."""
        now = time.monotonic()
        cutoff = now - window
        user_deque = self._apply_requests[user_id]
        while user_deque and user_deque[0] < cutoff:
            user_deque.popleft()

    def _is_banned(self, user_id: int) -> bool:
        """Проверяет, забанен ли пользователь."""
        if user_id not in self._banned:
            return False
        ban_until = self._banned[user_id]
        if time.monotonic() >= ban_until:
            # Бан истёк — удаляем
            del self._banned[user_id]
            return False
        return True

    def _ban_user(self, user_id: int) -> None:
        """Блокирует пользователя на RATE_LIMIT_BAN_DURATION секунд."""
        self._banned[user_id] = time.monotonic() + config.RATE_LIMIT_BAN_DURATION
        logger.warning(
            "User %d banned for %d seconds (rate limit exceeded)",
            user_id,
            config.RATE_LIMIT_BAN_DURATION,
        )

    def get_ban_remaining(self, user_id: int) -> int:
        """Возвращает оставшееся время бана в секундах (0 если не забанен)."""
        if not self._is_banned(user_id):
            return 0
        return int(self._banned[user_id] - time.monotonic())

    def check_rate_limit(self, user_id: int) -> bool:
        """
        Проверяет, может ли пользователь отправить запрос.
        Возвращает True если запрос разрешён, False если превышен лимит.

        Проверяет:
        1. Бан-лист
        2. Per-user лимит (RATE_LIMIT_PER_USER за RATE_LIMIT_USER_WINDOW сек)
        3. Global лимит (RATE_LIMIT_GLOBAL за RATE_LIMIT_GLOBAL_WINDOW сек)
        """
        # 1. Проверка бана
        if self._is_banned(user_id):
            logger.debug("User %d is banned, request denied", user_id)
            return False

        now = time.monotonic()

        # 2. Per-user лимит
        self._cleanup_user_window(user_id, config.RATE_LIMIT_USER_WINDOW)
        if len(self._user_requests[user_id]) >= config.RATE_LIMIT_PER_USER:
            self._ban_user(user_id)
            return False

        # 3. Global лимит
        self._cleanup_global_window(config.RATE_LIMIT_GLOBAL_WINDOW)
        if len(self._global_requests) >= config.RATE_LIMIT_GLOBAL:
            logger.warning("Global rate limit exceeded, request from %d denied", user_id)
            return False

        # Записываем запрос
        self._user_requests[user_id].append(now)
        self._global_requests.append(now)
        return True

    def check_apply_limit(self, user_id: int) -> bool:
        """
        Проверяет лимит подачи заявок (отдельный, более строгий лимит).
        Возвращает True если заявка разрешена, False если превышен лимит.

        Лимит: RATE_LIMIT_APPLY_PER_USER заявок за RATE_LIMIT_APPLY_WINDOW сек.
        """
        if self._is_banned(user_id):
            return False

        self._cleanup_apply_window(user_id, config.RATE_LIMIT_APPLY_WINDOW)
        if len(self._apply_requests[user_id]) >= config.RATE_LIMIT_APPLY_PER_USER:
            logger.warning(
                "Apply rate limit exceeded for user %d (%d/%d in %ds)",
                user_id,
                len(self._apply_requests[user_id]),
                config.RATE_LIMIT_APPLY_PER_USER,
                config.RATE_LIMIT_APPLY_WINDOW,
            )
            return False

        self._apply_requests[user_id].append(time.monotonic())
        return True

    def clear_user(self, user_id: int) -> None:
        """Очищает историю запросов пользователя (например, при выходе)."""
        self._user_requests.pop(user_id, None)
        self._apply_requests.pop(user_id, None)
        self._banned.pop(user_id, None)


# Глобальный экземпляр rate limiter
rate_limiter = RateLimiter()