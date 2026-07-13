"""
Точка входа VK бота.
Инициализация БД, регистрация RBAC-обработчиков, запуск LongPoll.
Поддерживает как text-команды, так и inline callback-события.
"""
import asyncio
import logging
import sys
import random
import json

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

from typing import Dict, Any, Optional

import aiohttp
from aiohttp import ClientOSError, ClientConnectionError

if __name__ == "__main__" and __package__ is None:
    import subprocess

    sys.exit(
        subprocess.run([sys.executable, "-m", "botapp.main"] + sys.argv[1:]).returncode
    )

from .config import config
from .dispatcher import Event, dispatcher
from .database import init_db, setup_rls, dispose_db
from .auth import get_user_by_vk_id, get_pending_user, activate_user, preload_all_roles_to_redis
from .command_registry import COMMANDS
from .session import session_manager
from .rate_limiter import rate_limiter
from myskladapi.scheduler import create_scheduler

# Импортируем все обработчики через пакет, чтобы декораторы выполнились
from .handlers import messages, admin, supervisor, seller, navigation

logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)


class VKBotClient:
    """Клиент для VK LongPoll API с поддержкой inline-клавиатур."""

    def __init__(self):
        self._session: Optional[aiohttp.ClientSession] = None
        self._ts: Optional[str] = None
        self._server: Optional[str] = None
        self._key: Optional[str] = None
        self._running = False

    async def _api_request(self, method: str, params: Dict[str, Any], retries: int = 3) -> Dict[str, Any]:
        """Универсальный метод для вызова VK API с повторными попытками при сетевых ошибках.
        Использует POST для больших методов (send, edit), иначе GET.
        При исчерпании попыток возвращает словарь с ошибкой, не выбрасывает исключение."""
        assert self._session is not None, "Session not initialized"
        url = f"https://api.vk.com/method/{method}"
        params["access_token"] = config.VK_GROUP_TOKEN
        params["v"] = config.VK_API_VERSION

        # Методы, которые могут иметь большие payload (длинный текст + клавиатура)
        post_methods = {"messages.send", "messages.edit", "messages.sendMessageEventAnswer"}

        last_error = None
        for attempt in range(retries):
            try:
                if method in post_methods:
                    async with self._session.post(url, data=params) as response:
                        data = await response.json()
                else:
                    async with self._session.get(url, params=params) as response:
                        data = await response.json()
                return data
            except (ClientOSError, ClientConnectionError, TimeoutError, asyncio.TimeoutError) as e:
                last_error = e
                if attempt < retries - 1:
                    wait = 2 ** attempt
                    logger.warning(
                        "API request %s failed (attempt %d/%d): %s. Retrying in %ds...",
                        method, attempt + 1, retries, e, wait,
                    )
                    await asyncio.sleep(wait)
            except Exception as e:
                last_error = e
                if attempt < retries - 1:
                    wait = 2 ** attempt
                    logger.warning(
                        "API request %s unexpected error (attempt %d/%d): %s. Retrying in %ds...",
                        method, attempt + 1, retries, e, wait,
                    )
                    await asyncio.sleep(wait)
                else:
                    logger.error(
                        "API request %s failed after %d attempts: %s",
                        method, retries, e,
                    )
                    return {"error": {"error_code": -1, "error_msg": str(e)}}

        logger.error(
            "API request %s failed after %d attempts: %s",
            method, retries, last_error,
        )
        return {"error": {"error_code": -1, "error_msg": str(last_error)}}

    async def _get_longpoll_server(self) -> Dict[str, Any]:
        data = await self._api_request(
            "groups.getLongPollServer", {"group_id": config.VK_GROUP_ID}
        )
        if "error" in data:
            raise RuntimeError(
                f"VK API error: {data['error'].get('error_msg', 'Unknown')}"
            )
        return data["response"]

    async def _send_message(
        self,
        peer_id: int,
        message: str,
        keyboard: Optional[dict] = None,
        attachment: Optional[str] = None,
    ) -> Optional[int]:
        """Отправляет сообщение. Возвращает message_id или None при ошибке."""
        params: Dict[str, Any] = {
            "peer_id": peer_id,
            "message": message,
            "random_id": random.randint(0, 2**63),
        }
        if keyboard is None:
            params["keyboard"] = "{}"
        else:
            # Validate keyboard before sending
            kb_json = json.dumps(keyboard, ensure_ascii=False)
            params["keyboard"] = kb_json
            
            # Detailed validation logging
            row_count = len(keyboard.get("buttons", []))
            logger.debug(f"Sending message with keyboard: {row_count} rows, {len(kb_json)} bytes")
            
            # Check for potential issues
            max_buttons_in_row = max((len(row) for row in keyboard.get("buttons", [])), default=0)
            if max_buttons_in_row > 10:
                logger.error(f"VALIDATION ERROR: Row has {max_buttons_in_row} buttons (max: 10)")
            if len(kb_json) > 40000:
                logger.error(f"VALIDATION ERROR: Keyboard too large: {len(kb_json)} bytes (max: 40000)")
            
            # If keyboard is invalid, send without it to prevent complete failure
            if row_count > 10 or max_buttons_in_row > 10 or len(kb_json) > 40000:
                logger.warning("Sending message without keyboard due to validation errors")
                params["keyboard"] = "{}"
        
        if attachment:
            params["attachment"] = attachment

        data = await self._api_request("messages.send", params)
        if "error" in data:
            error_msg = data["error"].get("error_msg", "")
            logger.error(
                "Failed to send to %d: %s", peer_id, error_msg
            )
            if keyboard:
                row_count = len(keyboard.get("buttons", []))
                logger.error(f"Keyboard had {row_count} rows when error occurred")
                logger.error(f"Keyboard JSON: {json.dumps(keyboard, ensure_ascii=False)[:1000]}")
            return None
        return data.get("response")

    async def _edit_message(
        self,
        peer_id: int,
        message_id: int,
        message: str,
        keyboard: Optional[dict] = None,
    ) -> bool:
        """Редактирует существующее сообщение (для обновления меню)."""
        params: Dict[str, Any] = {
            "peer_id": peer_id,
            "message_id": message_id,
            "message": message,
        }
        if keyboard is None:
            params["keyboard"] = "{}"
        else:
            # Validate keyboard before sending
            kb_json = json.dumps(keyboard, ensure_ascii=False)
            params["keyboard"] = kb_json
            
            # Detailed validation logging
            row_count = len(keyboard.get("buttons", []))
            logger.debug(f"Editing message with keyboard: {row_count} rows, {len(kb_json)} bytes")
            
            # Check for potential issues
            max_buttons_in_row = max((len(row) for row in keyboard.get("buttons", [])), default=0)
            if max_buttons_in_row > 10:
                logger.error(f"VALIDATION ERROR: Row has {max_buttons_in_row} buttons (max: 10)")
            if len(kb_json) > 40000:
                logger.error(f"VALIDATION ERROR: Keyboard too large: {len(kb_json)} bytes (max: 40000)")
            
            # If keyboard is invalid, send without it to prevent complete failure
            if row_count > 10 or max_buttons_in_row > 10 or len(kb_json) > 40000:
                logger.warning("Removing keyboard from edit due to validation errors")
                params["keyboard"] = "{}"

        data = await self._api_request("messages.edit", params)
        if "error" in data:
            error_msg = data["error"].get("error_msg", "")
            error_code = data["error"].get("error_code", -1)
            logger.error(
                "Failed to edit message %d: [code=%d] %s",
                message_id, error_code, error_msg,
            )
            if keyboard:
                row_count = len(keyboard.get("buttons", []))
                logger.error(f"Keyboard had {row_count} rows when error occurred")
                logger.error(f"Keyboard JSON: {json.dumps(keyboard, ensure_ascii=False)[:1000]}")
            return False
        return True

    async def _answer_callback(
        self,
        event_id: str,
        user_id: int,
        peer_id: int,
        event_data: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        Отвечает на callback-событие (чтобы убрать индикатор загрузки).
        """
        params: Dict[str, Any] = {
            "event_id": event_id,
            "user_id": user_id,
            "peer_id": peer_id,
        }
        if event_data:
            params["event_data"] = json.dumps(event_data, ensure_ascii=False)

        data = await self._api_request("messages.sendMessageEventAnswer", params)
        if "error" in data:
            logger.error(
                "Failed to answer callback: %s", data["error"].get("error_msg", "")
            )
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

    def _parse_event(self, update) -> Optional[Event]:
        """Парсит событие из LongPoll (поддерживает объектный и массивный форматы)."""
        if isinstance(update, dict):
            event_type = update.get("type")
            if event_type == "message_new":
                msg = update["object"]["message"]
                if msg.get("out", 0) != 0:
                    return None
                return Event(
                    event_id=msg.get("conversation_message_id") or msg["id"],
                    user_id=msg["from_id"],
                    peer_id=msg["peer_id"],
                    text=msg.get("text", ""),
                    payload={},
                    is_callback=False,
                    raw_event=update,
                )
            elif event_type == "message_event":
                """
                Событие от inline-кнопки (callback).
                VK API формат:
                {
                    "type": "message_event",
                    "object": {
                        "user_id": int,
                        "peer_id": int,
                        "event_id": str,
                        "payload": str (JSON),
                        "conversation_message_id": int,
                        ...
                    }
                }
                """
                obj = update.get("object", {})
                payload_str = obj.get("payload", "{}")
                try:
                    payload = (
                        json.loads(payload_str) if isinstance(payload_str, str) else payload_str
                    )
                except json.JSONDecodeError:
                    payload = {}

                return Event(
                    event_id=obj.get("conversation_message_id", 0),
                    user_id=obj.get("user_id", 0),
                    peer_id=obj.get("peer_id", 0),
                    text="",  # callback не содержит текста
                    payload=payload,
                    is_callback=True,
                    callback_event_id=obj.get("event_id"),
                    raw_event=update,
                )
            return None

        elif isinstance(update, list) and len(update) >= 6:
            if update[0] != 4:
                return None
            flags = update[2]
            if (flags & 2) or (flags & 4):
                return None
            peer_id = update[3]
            text = update[5] if update[5] else ""
            return Event(
                event_id=update[1],
                user_id=peer_id,
                peer_id=peer_id,
                text=text,
                payload={},
                is_callback=False,
            )
        return None

    def _register_handlers(self):
        """Регистрирует все команды из реестра с RBAC-ограничениями."""
        for cmd in COMMANDS:
            dispatcher.register_command(cmd.name, cmd.handler)
            if cmd.permission is not None:
                dispatcher.restrict_command(cmd.name, cmd.permission)
        dispatcher.register_default_handler(messages.handle_default_text)
        logger.info(f"Registered {len(COMMANDS)} commands")

    async def _approve_join_request(self, user_id: int) -> bool:
        """
        Одобряет заявку на вступление в закрытое сообщество через VK API.
        Использует метод groups.approveRequest.
        
        Документация: https://dev.vk.com/ru/method/groups.approveRequest
        """
        params: Dict[str, Any] = {
            "group_id": config.VK_GROUP_ID,
            "user_id": user_id,
        }
        data = await self._api_request("groups.approveRequest", params)
        if "error" in data:
            error_msg = data["error"].get("error_msg", "")
            logger.error("Failed to approve join request for user %d: %s", user_id, error_msg)
            return False
        logger.info("Join request approved for user %d", user_id)
        return True

    async def _handle_group_join(self, update: dict) -> None:
        """
        Обрабатывает событие group_join (заявка на вступление в сообщество).
        
        Логика:
        1. Проверяем rate limit (DDoS защита)
        2. Ищем пользователя в БД с is_active=False
        3. Если найден — одобряем заявку в VK + активируем в БД
        4. Если не найден — игнорируем (не одобряем)
        """
        obj = update.get("object", {})
        user_id = obj.get("user_id", 0)
        join_type = obj.get("join_type", "")
        
        logger.info("group_join event: user_id=%d, join_type=%s", user_id, join_type)
        
        if not user_id:
            return
        
        # Проверка rate limit (DDoS защита)
        if not rate_limiter.check_apply_limit(user_id):
            logger.warning("Apply rate limit exceeded for user %d, ignoring join request", user_id)
            return
        
        # Ищем пользователя в БД со статусом is_active=False
        pending_user = await get_pending_user(user_id)
        if not pending_user:
            logger.info("No pending user found for vk_id=%d, ignoring join request", user_id)
            return
        
        # Одобряем заявку в VK
        approved = await self._approve_join_request(user_id)
        if not approved:
            logger.error("Failed to approve VK join request for user %d", user_id)
            return
        
        # Активируем пользователя в БД
        success, message = await activate_user(user_id)
        if success:
            logger.info("User %d activated after join request approval", user_id)
            # Отправляем приветственное сообщение с inline-кнопкой "Начать"
            from .vk_keyboard import VKKeyboard
            kb = VKKeyboard()
            kb.add_callback_button("🚀 Начать", {"cmd": "main_menu"}, color="positive")
            await self._send_message(
                peer_id=user_id,
                message=(
                    "✅ **Заявка одобрена!**\n\n"
                    "Добро пожаловать в систему учёта смен!\n"
                    "Нажмите кнопку ниже для начала работы."
                ),
                keyboard=kb.get_keyboard(),
            )
        else:
            logger.error("Failed to activate user %d after VK approval: %s", user_id, message)

    async def _process_callback(self, event: Event) -> None:
        """
        Обрабатывает callback-событие от inline-кнопки.
        1. Отвечает на callback (убирает индикатор загрузки)
        2. Маршрутизирует к навигационному хендлеру
        3. Отправляет/редактирует сообщение с результатом
        """
        # 1. Отвечаем на callback (обязательно для inline-кнопок)
        await self._answer_callback(
            event_id=event.callback_event_id or "",
            user_id=event.user_id,
            peer_id=event.peer_id,
        )

        # 2. Маршрутизация
        from .handlers.navigation import route_callback

        result = await route_callback(event)

        if result is None:
            logger.warning("No handler for callback: %s", event.payload)
            return

        text, keyboard = result

        # 3. Пытаемся отредактировать последнее сообщение, если возможно
        session = session_manager.get_session(event.user_id)

        if session.last_message_id and session.last_peer_id == event.peer_id:
            edited = await self._edit_message(
                peer_id=event.peer_id,
                message_id=session.last_message_id,
                message=text,
                keyboard=keyboard,
            )
            if edited:
                return

        # Если не получилось отредактировать — отправляем новое
        msg_id = await self._send_message(event.peer_id, text, keyboard)
        if msg_id:
            session_manager.update_last_message(event.user_id, msg_id, event.peer_id)

    async def _run_catchup_once(self):
        """
        Однократная синхронизация при старте бота:
        запрашивает у сервера пропущенные даты и напрямую получает все продажи
        за каждую дату, последовательно сохраняя в БД.
        """
        from myskladapi.db_writer import get_last_moysklad_date_sync, get_store_to_point_id_sync
        from myskladapi.parser import MoySkladParser
        from myskladapi.sse_listener import sync_catchup
        from botapp.database import async_session_factory
        from myskladapi.db_writer import MoySkladDBWriter

        SERVER_URL = "http://localhost:8000"

        last_date = get_last_moysklad_date_sync()
        if not last_date:
            # БД пуста — подтягиваем все доступные даты с сервера
            last_date_str = "2020-01-01"
            logger.info("Catch-up: БД пуста. Запрашиваем все доступные даты с %s...", last_date_str)
        else:
            last_date_str = last_date.strftime("%Y-%m-%d")
        logger.info("Catch-up: последняя дата в БД %s. Запрашиваем пропущенные...", last_date_str)

        async def _save_date(date_str: str, shifts: dict) -> int:
            """Парсит смены за одну дату и сразу сохраняет в БД."""
            store_to_point_id = get_store_to_point_id_sync()
            parser = MoySkladParser()
            parsed = parser.parse_shifts_grouped(shifts, store_to_point_id)
            if not parsed:
                return 0
            async with async_session_factory() as session:
                writer = MoySkladDBWriter(session)
                return await writer.save_shifts(parsed)

        total_saved = await sync_catchup(SERVER_URL, last_date_str, _save_date)
        logger.info("Catch-up завершён: всего сохранено %d записей", total_saved)

    async def _run_sync_poll_loop(self):
        """
        Фоновый цикл poll-синхронизации: каждые 2 минуты запрашивает
        смены за вчерашний день и сохраняет в БД.
        """
        import aiohttp
        from datetime import datetime, timedelta
        from myskladapi.db_writer import get_store_to_point_id_sync, MoySkladDBWriter
        from myskladapi.parser import MoySkladParser
        from botapp.database import async_session_factory

        SERVER_URL = "http://localhost:8000"
        POLL_INTERVAL = 120  # секунд (2 минуты)

        logger.info("Poll-синхронизация МойСклад запущена (каждые %d сек)", POLL_INTERVAL)
        while self._running:
            try:
                yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
                logger.info("Poll-синхронизация: запрашиваем смены за %s", yesterday)

                shifts_url = f"{SERVER_URL.rstrip('/')}/api/v1/shifts"
                async with aiohttp.ClientSession() as http_session:
                    async with http_session.get(shifts_url, params={"date": yesterday}) as resp:
                        resp.raise_for_status()
                        data = await resp.json()

                if not data.get("success"):
                    logger.warning("Poll-синхронизация: API вернул ошибку: %s", data.get("message"))
                    await asyncio.sleep(POLL_INTERVAL)
                    continue

                shifts = data.get("shifts", {})
                total = data.get("total", 0)
                if not shifts:
                    logger.info("Poll-синхронизация: нет данных за %s", yesterday)
                else:
                    logger.info("Poll-синхронизация: получено %d смен из %d точек", total, len(shifts))

                    store_to_point_id = get_store_to_point_id_sync()
                    parser = MoySkladParser()
                    parsed = parser.parse_shifts_grouped(shifts, store_to_point_id)

                    if parsed:
                        async with async_session_factory() as session:
                            writer = MoySkladDBWriter(session)
                            saved = await writer.save_shifts(parsed)
                        logger.info("Poll-синхронизация: сохранено %d записей за %s", saved, yesterday)

            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.error("Poll-синхронизация: ошибка (%s)", e)

            await asyncio.sleep(POLL_INTERVAL)

    async def start(self):
        logger.info("Starting VK Bot...")
        await init_db()
        await setup_rls()
        
        # Загружаем роли всех существующих пользователей в Redis
        loaded = await preload_all_roles_to_redis()
        logger.info("Loaded %d user roles into Redis cache", loaded)
        
        # Запускаем слушатель LISTEN/NOTIFY для синхронизации Redis при изменениях в БД
        from .db_listener import listen_user_role_changes
        self._listener_task = asyncio.create_task(listen_user_role_changes())
        
        self._register_handlers()

        # Запуск планировщика МойСклад (ежедневный сбор в 2:00)
        self._scheduler = create_scheduler()
        self._scheduler.start()
        logger.info("Планировщик МойСклад запущен (ежедневно в 02:00)")

        self._session = aiohttp.ClientSession()
        try:
            await self._init_longpoll()
            self._running = True

            # Однократная синхронизация пропущенных данных (catch-up)
            await self._run_catchup_once()

            # Запуск фоновой poll-синхронизации (каждые 2 минуты)
            self._sync_poll_task = asyncio.create_task(self._run_sync_poll_loop())
            logger.info("Bot started. Listening for events...")
            while self._running:
                try:
                    updates = await self._poll_events()
                    for update in updates:
                        # Обработка события group_join (заявка на вступление в сообщество)
                        if isinstance(update, dict) and update.get("type") == "group_join":
                            await self._handle_group_join(update)
                            continue

                        event = self._parse_event(update)
                        if event is None:
                            continue

                        if event.is_callback:
                            # Обработка inline-кнопки
                            await self._process_callback(event)
                        else:
                            # Обработка обычного текстового сообщения
                            # Проверяем существование пользователя (без авто-создания)
                            user = await get_user_by_vk_id(event.user_id)
                            if not user:
                                # Пользователь не зарегистрирован — не обрабатываем
                                await self._send_message(
                                    peer_id=event.peer_id,
                                    message=(
                                        "👋 Добро пожаловать!\n\n"
                                        "❌ Вы не зарегистрированы в системе.\n"
                                        "Обратитесь к супервайзеру или администратору для добавления."
                                    ),
                                )
                                continue

                            # Режим чата с супервайзером: если активен — перенаправляем сообщение
                            chat_target = session_manager.get_chat_target(event.user_id)
                            if chat_target:
                                try:
                                    chat_peer_id = int(chat_target)
                                except (ValueError, TypeError):
                                    logger.error("Invalid chat_target vk_id: %s", chat_target)
                                    chat_peer_id = None
                                if chat_peer_id:
                                    await self._send_message(
                                        peer_id=chat_peer_id,
                                        message=f"📩 **От продавца (ID {event.user_id}):**\n\n{event.text}",
                                    )
                                await self._send_message(
                                    peer_id=event.peer_id,
                                    message="✅ Сообщение отправлено супервайзеру.",
                                )
                                continue

                            response = await dispatcher.dispatch(event)
                            if response:
                                if isinstance(response, tuple) and len(response) == 2:
                                    text, keyboard = response
                                else:
                                    text, keyboard = response, None

                                # Убираем клавиатуру с предыдущего сообщения бота
                                session = session_manager.get_session(event.user_id)
                                if session.last_message_id and session.last_peer_id == event.peer_id:
                                    await self._edit_message(
                                        peer_id=event.peer_id,
                                        message_id=session.last_message_id,
                                        message=text,
                                        keyboard=None,
                                    )
                                else:
                                    # Если ID последнего сообщения неизвестен (например, после перезапуска бота),
                                    # ищем последнее сообщение от бота в чате и убираем клавиатуру
                                    await self._remove_keyboard_from_last_bot_message(
                                        event.peer_id
                                    )

                                msg_id = await self._send_message(event.peer_id, text, keyboard)
                                if msg_id:
                                    session_manager.update_last_message(
                                        event.user_id, msg_id, event.peer_id
                                    )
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
            # Останавливаем слушатель LISTEN/NOTIFY
            if hasattr(self, '_listener_task') and self._listener_task:
                self._listener_task.cancel()
                try:
                    await self._listener_task
                except asyncio.CancelledError:
                    pass
            
            await self._session.close()
            await dispose_db()
            from .redis_client import close_redis
            await close_redis()
            logger.info("Bot stopped.")

    async def _remove_keyboard_from_last_bot_message(self, peer_id: int) -> None:
        """Ищет последнее сообщение бота в чате и убирает клавиатуру."""
        try:
            history = await self._api_request(
                "messages.getHistory", {"peer_id": peer_id, "count": 20}
            )
            if "error" in history:
                return
            items = history.get("response", {}).get("items", [])
            # Ищем последнее исходящее сообщение от группы (бота)
            for msg in items:
                # from_id группы обычно отрицательный (например, -123456)
                if str(msg.get("from_id")) == str(-config.VK_GROUP_ID) or msg.get("out") == 1:
                    await self._edit_message(
                        peer_id=peer_id,
                        message_id=msg["id"],
                        message=msg.get("text", ""),
                        keyboard=None,
                    )
                    break
        except Exception as e:
            logger.error("Failed to remove keyboard from last bot message: %s", e)

    async def stop(self):
        self._running = False
        if hasattr(self, '_scheduler') and self._scheduler and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            logger.info("Планировщик МойСклад остановлен")
        if hasattr(self, '_sync_poll_task') and self._sync_poll_task:
            self._sync_poll_task.cancel()
            try:
                await self._sync_poll_task
            except asyncio.CancelledError:
                pass
            logger.info("Poll-синхронизация МойСклад остановлена")


async def main():
    bot = VKBotClient()
    if not config.VK_GROUP_TOKEN:
        logger.error("VK_GROUP_TOKEN not set!")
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
    if __package__ is None:
        import subprocess, sys

        sys.exit(
            subprocess.run([sys.executable, "-m", "botapp.main"] + sys.argv[1:]).returncode
        )
    else:
        asyncio.run(main())