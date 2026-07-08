"""
Обработчики сообщений VK бота.
Реализуют бизнес-логику команд.

Принципы из исследования:
- Идемпотентность: обработка повторных команд безопасна
- AsyncRetry: автоматические повторы при сбоях внешних сервисов
- Изоляция сбоев: ошибка в одном обработчике не влияет на другие
"""
import logging
from typing import Optional, Tuple, Union

from ..dispatcher import Event
from ..utils import AsyncRetry, sanitize_text
from ..config import config
from ..command_registry import COMMANDS, register_command
from .navigation import handle_main_menu
from ..session import session_manager

logger = logging.getLogger(__name__)




@register_command("start", "Начать")
async def handle_start(event: Event, args: str) -> Tuple[str, Optional[dict]]:
    """
    Обработчик команды /start.
    Показывает главное меню с inline-кнопками в зависимости от роли.
    """
    return await handle_main_menu(event)


@register_command("help", "Справка")
async def handle_help(event: Event, args: str) -> Tuple[str, Optional[dict]]:
    """
    Обработчик команды /help.
    Показывает главное меню с inline-кнопками в зависимости от роли.
    """
    return await handle_main_menu(event)


@register_command("menu", "Главное меню")
async def handle_menu(event: Event, args: str) -> Tuple[str, Optional[dict]]:
    """
    Обработчик команды /menu.
    Возвращает главное меню с inline-кнопками в зависимости от роли.
    """
    return await handle_main_menu(event)


@register_command("info", "Информация о боте")
async def handle_info(event: Event, args: str) -> str:
    """
    Обработчик команды /info.
    Показывает информацию о состоянии бота.
    """
    from ..dispatcher import dispatcher
    queue_size = await dispatcher.get_queue_size()
    return (
        "🤖 Информация о боте:\n\n"
        f"• Архитектура: Event-Driven (EDA)\n"
        f"• Коммуникация: синхронная на границе, асинхронная внутри\n"
        f"• Очередь задач: {queue_size} событий в очереди\n"
        f"• Отказоустойчивость: изоляция сбоев + retry\n"
        f"• Идемпотентность: да\n\n"
        "🔹 Принципы из исследования:\n"
        "  • Бери синхронность на границе\n"
        "  • Будь асинхронным внутри\n"
        "  • Обеспечивай изоляцию сбоев"
    )


@register_command("echo", "Эхо-тест")
async def handle_echo(event: Event, args: str) -> str:
    """
    Обработчик команды /echo.
    Возвращает текст, отправленный пользователем (для тестирования).
    """
    if not args:
        return "✏️ Использование: /echo <текст>\n\nПример: /echo Привет, мир!"
    text = sanitize_text(args)
    return f"🔊 Эхо: {text}"


@AsyncRetry(max_retries=2, delay=0.5)
@register_command("calculate", "Математические вычисления")
async def handle_calculate(event: Event, args: str) -> str:
    """
    Обработчик команды /calculate.
    Выполняет математические вычисления.
    """
    if not args:
        return (
            "🧮 Использование: /calculate <выражение>\n\n"
            "Примеры:\n"
            "  /calculate 2 + 2\n"
            "  /calculate 15 * 3\n"
            "  /calculate (100 + 200) / 3"
        )
    expression = sanitize_text(args)
    try:
        allowed_chars = set("0123456789+-*/(). ")
        if not all(c in allowed_chars for c in expression):
            raise ValueError("Недопустимые символы в выражении")
        result = eval(expression, {"__builtins__": {}}, {})
        return f"🧮 Результат: {expression} = **{result}**"
    except ZeroDivisionError:
        return "⚠️ Ошибка: деление на ноль!"
    except (SyntaxError, ValueError) as e:
        return f"⚠️ Ошибка в выражении: {e}"
    except Exception as e:
        logger.error("Calculate error: %s", e)
        return "⚠️ Не удалось вычислить выражение. Проверьте формат."


async def handle_default_text(event: Event) -> Union[str, Tuple[str, Optional[dict]], None]:
    """
    Обработчик текстовых сообщений (без команды).
    Отвечает в режиме диалога.
    """
    text = sanitize_text(event.text)
    if not text:
        return None

    text_lower = text.lower()

    # Обработка специальных ожиданий ввода
    session = session_manager.get_session(event.user_id)
    if session.awaiting_text_input:
        action = session.text_input_action
        if action == "admin_add_user_vk_id":
            vk_id_str = text.strip()
            if not vk_id_str:
                from ..vk_keyboard import VKKeyboard
                kb = VKKeyboard()
                kb.add_back_button({"cmd": "menu", "menu": "admin_users"})
                return "❌ VK ID не может быть пустым. Попробуйте ещё раз:", kb.get_keyboard()
            session.pending_add_user_data["vk_id"] = vk_id_str
            session_manager.set_awaiting_text(event.user_id, "")
            from ..vk_keyboard import VKKeyboard
            kb = VKKeyboard()
            kb.add_callback_button("👑 Администратор", {"cmd": "admin_add_user_create", "role": config.ROLE_ADMIN}, color="primary")
            kb.add_callback_button("🔍 Супервайзер", {"cmd": "admin_add_user_create", "role": config.ROLE_SUPERVISOR}, color="primary")
            kb.add_callback_button("🛒 Продавец", {"cmd": "admin_add_user_create", "role": config.ROLE_SELLER}, color="primary")
            kb.add_back_button({"cmd": "menu", "menu": "admin_users"})
            return (
                f"👤 **Добавление пользователя (VK ID: {vk_id_str})**\n\nВыберите роль:",
                kb.get_keyboard()
            )
        elif action == "supervisor_add_seller_vk_id":
            vk_id_str = text.strip()
            if not vk_id_str:
                from ..vk_keyboard import VKKeyboard
                kb = VKKeyboard()
                kb.add_back_button({"cmd": "supervisor_main"})
                return "❌ VK ID не может быть пустым. Попробуйте ещё раз:", kb.get_keyboard()
            from ..auth import create_pending_user
            success, message, user = await create_pending_user(
                vk_id=vk_id_str,
                role=config.ROLE_SELLER,
                username=f"user_{vk_id_str}",
            )
            session_manager.set_awaiting_text(event.user_id, None)
            session.pending_add_user_data = {}
            session.clear_navigation()
            from ..handlers.navigation import build_seller_main_menu
            kb = build_seller_main_menu(False)
            if success:
                return (
                    f"✅ Продавец добавлен!\n\nVK ID: {vk_id_str}\nРоль: 🛒 Продавец\nСтатус: ⏳ Ожидает заявку\n\n"
                    f"Пользователь должен подать заявку в сообществе — бот автоматически её одобрит.",
                    kb.get_keyboard()
                )
            return message, kb.get_keyboard()
        elif action == "close_shift_balance":
            try:
                balance = float(text.strip().replace(",", "."))
                if balance < 0:
                    raise ValueError
            except ValueError:
                return "⚠️ Неверный формат. Введите число (например: 15000.50):", None
            from ..auth import get_user_by_vk_id
            user = await get_user_by_vk_id(event.user_id)
            if not user:
                return "❌ Пользователь не найден.", None
            session = session_manager.get_session(event.user_id)
            shift_id = session.pending_data.get("shift_id")
            if not shift_id:
                return "❌ Ошибка: смена не выбрана.", None
            from decimal import Decimal
            from ..services.shift_service import close_shift
            success, message, _ = await close_shift(
                shift_id=shift_id,
                user_id=user.id,
                real_balance=Decimal(str(balance)),
                document_path="",
                document_name="document",
            )
            session.clear_pending()
            session.clear_navigation()
            from ..handlers.navigation import build_seller_main_menu
            kb = build_seller_main_menu(False)
            return message, kb.get_keyboard()
        else:
            session_manager.set_awaiting_text(event.user_id, "")
            return await handle_main_menu(event)

    # Обработка кнопки «Начать» (как /start)
    if text_lower in {"начать", "start", "старт"}:
        return await handle_main_menu(event)

    if "привет" in text_lower or "здравствуй" in text_lower or "хай" in text_lower:
        return f"� Привет! Чем могу помочь? Напишите /help для списка команд."
    elif "как дела" in text_lower or "как ты" in text_lower:
        return "💪 Всё отлично! Работаю в асинхронном режиме, очередь не переполнена. Готов помочь!"
    elif "спасиб" in text_lower or "благодар" in text_lower:
        return "🙌 Всегда пожалуйста! Обращайтесь."
    elif "пока" in text_lower or "до свидания" in text_lower:
        return "👋 До свидания! Буду рядом, если понадоблюсь."
    elif "бот" in text_lower:
        return "🤖 Да, я бот! Работаю на архитектуре Event-Driven. Синхронность на границе, асинхронность внутри."
    elif "calculate" in text_lower or "вычисл" in text_lower or "посчитай" in text_lower:
        return "🧮 Хотите что-то вычислить? Используйте команду /calculate\nНапример: /calculate 2 + 2 * 3"
    else:
        return (
            f"🤔 Вы написали: \"{text[:100]}\"\n\n"
            f"Я не совсем понял ваше сообщение.\n"
            f"Введите /help чтобы увидеть список доступных команд."
        )