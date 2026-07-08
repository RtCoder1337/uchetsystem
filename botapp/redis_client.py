"""
Async Redis клиент для кэширования ролей пользователей (RBAC).
Ключ: user_role:{vk_id} → значение: роль (admin/supervisor/seller)
Без TTL — хранится бессрочно, обновляется при смене роли.
"""
import logging
from typing import Optional

import redis.asyncio as redis

from .config import config

logger = logging.getLogger(__name__)

# ConnectionPool — эффективно для 100+ пользователей
_pool = redis.ConnectionPool.from_url(
    config.REDIS_URL,
    decode_responses=True,
    max_connections=50,
)

# Глобальный клиент
redis_client = redis.Redis(connection_pool=_pool)


async def get_cached_role(vk_id: str) -> Optional[str]:
    """
    Получает роль пользователя из Redis.
    Возвращает роль (admin/supervisor/seller) или None, если ключа нет.
    """
    try:
        value = await redis_client.get(f"user_role:{vk_id}")
        return str(value) if value is not None else None
    except Exception as e:
        logger.error("Redis get_cached_role error for vk_id=%s: %s", vk_id, e)
        return None


async def set_cached_role(vk_id: str, role: str) -> None:
    """
    Кэширует роль пользователя в Redis без TTL.
    Используется при первом обращении, активации, создании пользователя.
    """
    try:
        await redis_client.set(f"user_role:{vk_id}", role)
    except Exception as e:
        logger.error("Redis set_cached_role error for vk_id=%s: %s", vk_id, e)


async def update_cached_role(vk_id: str, new_role: str) -> None:
    """
    Обновляет роль при смене (перезапись значения).
    Вызывается из set_user_role().
    """
    try:
        await redis_client.set(f"user_role:{vk_id}", new_role)
        logger.info("Redis role updated for vk_id=%s: %s", vk_id, new_role)
    except Exception as e:
        logger.error("Redis update_cached_role error for vk_id=%s: %s", vk_id, e)


async def delete_cached_role(vk_id: str) -> None:
    """
    Удаляет кэш роли (например, при удалении пользователя).
    """
    try:
        await redis_client.delete(f"user_role:{vk_id}")
    except Exception as e:
        logger.error("Redis delete_cached_role error for vk_id=%s: %s", vk_id, e)


async def close_redis() -> None:
    """Закрывает соединение с Redis при остановке бота."""
    try:
        await _pool.disconnect()
        logger.info("Redis connection closed")
    except Exception as e:
        logger.error("Redis close error: %s", e)