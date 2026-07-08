"""
Асинхронный диспетчер событий (Event-Driven Architecture).
Реализует принцип: синхронность на границе, асинхронность внутри.

Event — командное сообщение от пользователя.
Dispatcher маршрутизирует события к соответствующим обработчикам.
Очередь задач обеспечивает обратное давление (backpressure).
"""
import asyncio
import logging
from typing import Callable, Awaitable, Dict, Any, Optional, Union, Tuple

from .config import config
from .utils import extract_command, is_idempotent_key
from .rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


class Event:
    """
    Событие — атомарная единица обработки.
    Содержит данные о сообщении и его контекст.
    Поддерживает как text-команды, так и callback-события от inline-кнопок.
    """

    def __init__(
        self,
        event_id: int,
        user_id: int,
        peer_id: int,
        text: str,
        payload: Optional[Dict[str, Any]] = None,
        is_callback: bool = False,
        callback_event_id: Optional[str] = None,
        raw_event: Optional[Dict[str, Any]] = None,
    ):
        self.event_id = event_id
        self.user_id = user_id
        self.peer_id = peer_id
        self.text = text
        self.payload = payload or {}
        self.is_callback = is_callback
        self.callback_event_id = callback_event_id
        self.raw_event = raw_event or {}


class Dispatcher:
    """
    Диспетчер событий.
    - Принимает события из VK LongPoll
    - Маршрутизирует к зарегистрированным обработчикам
    - Обеспечивает изоляцию сбоев (один упавший обработчик не ломает другие)
    - Реализует идемпотентность через ключи событий
    """

    def __init__(self):
        # Регистрация обработчиков: {команда: handler}
        self._command_handlers: Dict[str, Callable[..., Awaitable[Optional[str]]]] = {}
        # Обработчик текста по умолчанию (не команды)
        self._default_handler: Optional[Callable[..., Awaitable[Union[str, Tuple[str, Optional[dict]], None]]]] = None
        # RBAC: словарь {команда: required_permission}
        self._role_restricted_commands: Dict[str, str] = {}
        # Множество обработанных событий (идемпотентность)
        self._processed_events: set = set()
        # Асинхронная очередь задач (backpressure)
        self._task_queue: asyncio.Queue = asyncio.Queue(
            maxsize=config.QUEUE_MAX_SIZE
        )

    def register_command(
        self,
        command: str,
        handler: Callable[..., Awaitable[Optional[str]]],
    ):
        """Регистрирует обработчик для команды."""
        self._command_handlers[command.lower()] = handler
        logger.info("Registered command handler: /%s", command)

    def register_default_handler(
        self,
        handler: Callable[..., Awaitable[Union[str, Tuple[str, Optional[dict]], None]]],
    ):
        """Регистрирует обработчик для текстовых сообщений без команды."""
        self._default_handler = handler
        logger.info("Registered default text handler")

    async def dispatch(self, event: Event) -> Union[str, Tuple[str, Optional[dict]], None]:
        """
        Маршрутизирует событие к обработчику с проверкой RBAC.
        """
        # 1. Проверка идемпотентности
        idem_key = is_idempotent_key(event.event_id, event.user_id)
        if idem_key in self._processed_events:
            logger.debug("Duplicate event skipped: %d", event.event_id)
            return None

        # 1.5. Проверка rate limit (защита от DDoS)
        # Применяется только к неактивным пользователям (awaiting approval)
        # Активные пользователи не ограничиваются по сообщениям
        from .auth import get_user_by_vk_id
        user_obj = await get_user_by_vk_id(event.user_id)
        if user_obj is not None and not user_obj.is_active:
            if not rate_limiter.check_rate_limit(event.user_id):
                ban_remaining = rate_limiter.get_ban_remaining(event.user_id)
                if ban_remaining > 0:
                    logger.warning("User %d banned (rate limit), %ds remaining", event.user_id, ban_remaining)
                    return f"⚠️ Вы заблокированы за превышение лимита запросов. Подождите {ban_remaining} сек."
                logger.warning("User %d rate limited", event.user_id)
                return "⚠️ Слишком много запросов. Подождите немного и попробуйте снова."

        # 2. Постановка в очередь (backpressure)
        try:
            await asyncio.wait_for(
                self._task_queue.put(event),
                timeout=config.QUEUE_TIMEOUT,
            )
        except asyncio.TimeoutError:
            logger.warning("Task queue full, dropping event: %d", event.event_id)
            return "⚠️ Сервер перегружен. Пожалуйста, повторите попытку позже."

        try:
            # 3. Извлечение команды
            cmd_result = extract_command(event.text, config.COMMAND_PREFIX)

            if cmd_result:
                command, args = cmd_result
                handler = self._command_handlers.get(command)

                if handler:
                    # RBAC: проверяем, есть ли у команды ограничение по роли
                    if command in self._role_restricted_commands:
                        # Ленивый импорт auth — чтобы избежать циклических зависимостей
                        from .auth import get_user_by_vk_id, RBAC
                        user = await get_user_by_vk_id(event.user_id)
                        required_permission = self._role_restricted_commands[command]
                        if user and not RBAC.has_permission(user.role, required_permission):
                            logger.warning(
                                "Access denied: user %d role=%s tried /%s",
                                event.user_id, user.role, command,
                            )
                            role_labels = {
                                config.ROLE_ADMIN: "👑 Администратора",
                                config.ROLE_SUPERVISOR: "🔍 Супервайзера",
                                config.ROLE_SELLER: "🛒 Продавца",
                            }
                            return (
                                f"❌ У вас нет прав для команды /{command}.\n"
                                f"Требуется роль: {role_labels.get(required_permission, required_permission)}"
                            )

                    logger.info(
                        "Dispatching command /%s from user %d",
                        command,
                        event.user_id,
                    )
                    response = await handler(event, args)
                else:
                    response = (
                        f"❌ Неизвестная команда: /{command}.\n"
                        f"Введите /help для списка доступных команд."
                    )
            elif self._default_handler:
                logger.info(
                    "Dispatching text from user %d: %s",
                    event.user_id,
                    event.text[:50],
                )
                response = await self._default_handler(event)
            else:
                return None

            # 4. Отметить как обработанное (идемпотентность)
            self._processed_events.add(idem_key)

            return response

        except Exception as e:
            logger.error(
                "Error processing event %d from user %d: %s",
                event.event_id,
                event.user_id,
                e,
                exc_info=True,
            )
            return "⚠️ Произошла внутренняя ошибка. Мы уже работаем над её устранением."

        finally:
            try:
                self._task_queue.task_done()
            except ValueError:
                pass

    def restrict_command(self, command: str, required_permission: str):
        """Ограничивает команду по роли (RBAC)."""
        self._role_restricted_commands[command] = required_permission

    async def get_queue_size(self) -> int:
        """Возвращает текущий размер очереди задач (backpressure metric)."""
        return self._task_queue.qsize()


# Глобальный экземпляр диспетчера
dispatcher = Dispatcher()