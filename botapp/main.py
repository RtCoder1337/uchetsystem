"""
Точка входа VK бота.
Инициализация БД, регистрация RBAC-обработчиков, запуск LongPoll.
"""
import asyncio
import logging
import sys
from typing import Dict, Any, Optional

import aiohttp

from botapp.config import config
from botapp.dispatcher import Event, dispatcher
from botapp.database import init_db, setup_rls, dispose_db
from botapp.auth import get_or_create_user

# Общие обработчики
from botapp.handlers.messages import (
    handle_start,
    handle_help,
    handle_info,
    handle_default_text,
)
# Администратор
from botapp.handlers.admin import (
    handle_admin_help,
    handle_add_city,
    handle_cities,
    handle_add_point,
    handle_set_role,
    handle_user_info,
    handle_assign_point,
    handle_assign_city,
)
# Супервайзер
from botapp.handlers.supervisor import (
    handle_supervisor_help,
    handle_my_points,
    handle_supervisor_shifts,
    handle_active_shifts,
)
# Продавец
from botapp.handlers.seller import (
    handle_seller_help,
    handle_my_point,
    handle_open_shift,
    handle_close_shift,
    handle_my_shift,
    handle_my_shifts,
    handle_cancel,
)

logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)


class VKBotClient:
    """Клиент для VK LongPoll API."""

    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._ts: Optional[str] = None
        self._server: Optional[str] = None
        self._key: Optional[str] = None
        self._running = False

    async def _get_longpoll_server(self) -> Dict[str, Any]:
        assert self._session is not None, "Session not initialized"
        url = "https://api.vk.com/method/groups.getLongPollServer"
        params = {
            "group_id": config.VK_GROUP_ID,
            "access_token": config.VK_GROUP_TOKEN,
            "v": config.VK_API_VERSION,
        }
        async with self._session.get(url, params=params) as response:
            data = await response.json()
            if "error" in data:
                raise RuntimeError(f"VK API error: {data['error'].get('error_msg', 'Unknown')}")
            return data["response"]

    async def _send_message(self, peer_id: int, message: str) -> bool:
        assert self._session is not None, "Session not initialized"
        url = "https://api.vk.com/method/messages.send"
        params = {
            "peer_id": peer_id,
            "message": message,
            "random_id": 0,
            "access_token": config.VK_GROUP_TOKEN,
            "v": config.VK_API_VERSION,
        }
        async with self._session.get(url, params=params) as response:
            data = await response.json()
            if "error" in data:
                logger.error("Failed to send to %d: %s", peer_id, data["error"].get("error_msg", ""))
                return False
            return True

    async def _poll_events(self) -> list:
        assert self._session is not None, "Session not initialized"
        url = self._server or ""
        params = {
            "act": "a_check",
            "key": self._key,
            "ts": self._ts,
            "wait": config.LONGPOLL_WAIT,
            "mode": config.LONGPOLL_MODE,
        }
        async with self._session.get(url, params=params) as response:
            data = await response.json()
            if "ts" in data:
                self._ts = data["ts"]
            if "failed" in data:
                code = data["failed"]
                if code == 1:
                    logger.warning("LongPoll: expired ts")
                    return data.get("updates", [])
                elif code in (2, 3):
                    logger.warning("LongPoll: key expired (%d), reconnecting", code)
                    await self._init_longpoll()
                    return []
                else:
                    logger.error("LongPoll: unknown fail %d", code)
                    return []
            return data.get("updates", [])

    async def _init_longpoll(self):
        sd = await self._get_longpoll_server()
        self._server = sd["server"]
        self._key = sd["key"]
        self._ts = sd["ts"]
        logger.info("LongPoll initialized")

    def _parse_event(self, update: list) -> Optional[Event]:
        if not update or len(update) < 3:
            return None
        if update[0] != 4:
            return None
        event_id = update[1]
        flags = update[2]
        peer_id = update[3]
        text = update[5] if len(update) > 5 else ""
        if not (flags & 2) or (flags & 512):
            return None
        return Event(event_id=event_id, user_id=peer_id, peer_id=peer_id, text=text)

    def _register_handlers(self):
        """Регистрирует все обработчики команд с учётом ролей."""

        # Общие команды (для всех ролей)
        dispatcher.register_command("start", handle_start)
        dispatcher.register_command("info", handle_info)
        dispatcher.register_default_handler(handle_default_text)

        # Команды продавца
        dispatcher.register_command("open_shift", handle_open_shift)
        dispatcher.register_command("close_shift", handle_close_shift)
        dispatcher.register_command("my_shift", handle_my_shift)
        dispatcher.register_command("my_shifts", handle_my_shifts)
        dispatcher.register_command("my_point", handle_my_point)
        dispatcher.register_command("cancel", handle_cancel)

        # Команды супервайзера
        dispatcher.register_command("my_points", handle_my_points)
        dispatcher.register_command("shifts", handle_supervisor_shifts)
        dispatcher.register_command("active_shifts", handle_active_shifts)

        # Команды администратора
        dispatcher.register_command("add_city", handle_add_city)
        dispatcher.register_command("cities", handle_cities)
        dispatcher.register_command("add_point", handle_add_point)
        dispatcher.register_command("set_role", handle_set_role)
        dispatcher.register_command("user_info", handle_user_info)
        dispatcher.register_command("assign_point", handle_assign_point)
        dispatcher.register_command("assign_city", handle_assign_city)

        # Help — обрабатываем роль-зависимую справку
        # В handle_help мы будем проверять роль динамически

        logger.info("Handlers registered")

    async def start(self):
        """Запуск: инициализация БД, регистрация, LongPoll."""
        logger.info("Starting VK Bot...")

        # 1. Инициализация БД
        logger.info("Initializing database...")
        await init_db()
        await setup_rls()

        # 2. Регистрация обработчиков
        self._register_handlers()

        self._session = aiohttp.ClientSession()

        try:
            await self._init_longpoll()
            self._running = True
            logger.info("Bot started. Listening for events...")

            while self._running:
                try:
                    updates = await self._poll_events()
                    for update in updates:
                        event = self._parse_event(update)
                        if event is None:
                            continue

                        # Автоматическая регистрация нового пользователя
                        await get_or_create_user(
                            vk_id=event.user_id,
                            username=f"user_{event.user_id}",
                        )

                        response = await dispatcher.dispatch(event)
                        if response:
                            await self._send_message(event.peer_id, response)

                except asyncio.CancelledError:
                    break
                except Exception as e:
                    logger.error("Polling error: %s. Reconnecting...", e, exc_info=True)
                    await asyncio.sleep(5)
                    try:
                        await self._init_longpoll()
                    except Exception as re:
                        logger.error("Reconnect failed: %s", re)

        finally:
            await self._session.close()
            await dispose_db()
            logger.info("Bot stopped.")

    async def stop(self):
        self._running = False


async def main():
    bot = VKBotClient()

    if not config.VK_GROUP_TOKEN:
        logger.error("VK_GROUP_TOKEN not set!")
        logger.info("Usage: set VK_GROUP_TOKEN=your_token && python -m botapp.main")
        return
    if not config.VK_GROUP_ID:
        logger.error("VK_GROUP_ID not set!")
        return

    try:
        await bot.start()
    except KeyboardInterrupt:
        logger.info("Shutdown signal received")
        await bot.stop()


if __name__ == "__main__":
    asyncio.run(main())