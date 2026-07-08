"""
Слушатель PostgreSQL LISTEN/NOTIFY для синхронизации Redis-кэша ролей.
Слушает канал 'user_role_changes' и обновляет Redis при любых изменениях в БД
(включая прямые SQL-запросы, не только через бота).
"""
import asyncio
import json
import logging
from typing import Any, Optional

import asyncpg

from .config import config

logger = logging.getLogger(__name__)


def _get_asyncpg_url() -> str:
    """Преобразует DATABASE_URL для asyncpg (убирает +asyncpg)."""
    url = config.DATABASE_URL
    # postgresql+asyncpg://... → postgresql://...
    return url.replace("+asyncpg", "")


async def listen_user_role_changes() -> None:
    """
    Слушает NOTIFY от PostgreSQL на канале 'user_role_changes'.
    При получении уведомления обновляет Redis-кэш:
    - insert/update → set_cached_role(vk_id, role)
    - delete → delete_cached_role(vk_id)
    
    Запускается как фоновая задача при старте бота.
    """
    from .redis_client import set_cached_role, delete_cached_role
    
    conn: Optional[asyncpg.Connection] = None
    handler_ref = None
    try:
        conn = await asyncpg.connect(_get_asyncpg_url())
        logger.info("LISTEN: подключение к PostgreSQL установлено")
        
        async def _on_notification(connection, pid, channel, payload):
            try:
                data = json.loads(payload)
                action = data.get("action")
                vk_id = data.get("vk_id")
                
                if action == "delete":
                    await delete_cached_role(vk_id)
                    logger.info("LISTEN: Redis key deleted for vk_id=%s", vk_id)
                elif action in ("insert", "update"):
                    role = data.get("role")
                    if role:
                        await set_cached_role(vk_id, role)
                        logger.info("LISTEN: Redis key updated for vk_id=%s → %s", vk_id, role)
            except Exception as e:
                logger.error("LISTEN: ошибка обработки уведомления: %s", e)
        
        handler_ref = _on_notification
        assert conn is not None, "Connection should be established"
        await conn.add_listener("user_role_changes", _on_notification)
        logger.info("LISTEN: слушатель канала 'user_role_changes' запущен")
        
        # Бесконечный цикл — держим соединение активным
        while True:
            await asyncio.sleep(3600)
            
    except asyncio.CancelledError:
        logger.info("LISTEN: слушатель остановлен")
        raise
    except Exception as e:
        logger.error("LISTEN: ошибка: %s", e)
    finally:
        if conn:
            try:
                if handler_ref:
                    await conn.remove_listener("user_role_changes", handler_ref)
            except Exception:
                pass
            await conn.close()
            logger.info("LISTEN: соединение с PostgreSQL закрыто")
