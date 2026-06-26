"""
Обработчики сообщений VK бота.
Реализуют бизнес-логику команд.

Принципы из исследования:
- Идемпотентность: обработка повторных команд безопасна
- AsyncRetry: автоматические повторы при сбоях внешних сервисов
- Изоляция сбоев: ошибка в одном обработчике не влияет на другие
"""
import logging
from typing import Optional

from botapp.dispatcher import Event
from botapp.utils import AsyncRetry, sanitize_text

logger = logging.getLogger(__name__)


async def handle_start(event: Event, args: str) -> str:
    """
    Обработчик команды /start.
    Выводит приветственное сообщение.
    """
    return (
        "👋 Привет! Я VK бот.\n\n"
        "Я работаю на асинхронной Event-Driven архитектуре:\n"
        "  • Синхронность на границе (быстрый ответ)\n"
        "  • Асинхронность внутри (отказоустойчивость)\n"
        "  • Изоляция сбоев (один сервис не ломает другие)\n\n"
        "Введите /help для списка команд."
    )


async def handle_help(event: Event, args: str) -> str:
    """
    Обработчик команды /help.
    Показывает список доступных команд.
    """
    return (
        "📋 Доступные команды:\n\n"
        "🔹 /start — приветствие\n"
        "🔹 /help — эта справка\n"
        "🔹 /echo <текст> — эхо-тест (проверка работы)\n"
        "🔹 /calculate <выражение> — математические вычисления\n"
        "🔹 /info — информация о боте\n\n"
        "📌 Просто отправьте текст — бот ответит в режиме диалога."
    )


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
async def handle_calculate(event: Event, args: str) -> str:
    """
    Обработчик команды /calculate.
    Выполняет математические вычисления.
    Принцип: изоляция сбоев — сервис calculate может упасть, бот продолжит работу.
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
        # Безопасное вычисление математического выражения
        # Разрешены только: цифры, операторы + - * / ( ) . пробел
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
        return (
            "⚠️ Не удалось вычислить выражение. "
            "Проверьте формат и попробуйте снова."
        )


async def handle_info(event: Event, args: str) -> str:
    """
    Обработчик команды /info.
    Показывает информацию о состоянии бота.
    """
    from botapp.dispatcher import dispatcher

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


async def handle_default_text(event: Event) -> Optional[str]:
    """
    Обработчик текстовых сообщений (без команды).
    Отвечает в режиме диалога.
    """
    text = sanitize_text(event.text)

    if not text:
        return None

    # Простой диалоговый движок на основе ключевых слов
    text_lower = text.lower()

    if "привет" in text_lower or "здравствуй" in text_lower or "хай" in text_lower:
        return f"👋 Привет! Чем могу помочь? Напишите /help для списка команд."

    elif "как дела" in text_lower or "как ты" in text_lower:
        return (
            "💪 Всё отлично! Работаю в асинхронном режиме, "
            "очередь задач не переполнена. Готов помочь!"
        )

    elif "спасиб" in text_lower or "благодар" in text_lower:
        return "🙌 Всегда пожалуйста! Обращайтесь."

    elif "пока" in text_lower or "до свидания" in text_lower:
        return "👋 До свидания! Буду рядом, если понадоблюсь."

    elif "бот" in text_lower:
        return (
            "🤖 Да, я бот! Работаю на архитектуре Event-Driven.\n"
            "Синхронность на границе, асинхронность внутри. "
            "Надёжно и масштабируемо!"
        )

    elif "calculate" in text_lower or "вычисл" in text_lower or "посчитай" in text_lower:
        return (
            "🧮 Хотите что-то вычислить? Используйте команду /calculate\n"
            "Например: /calculate 2 + 2 * 3"
        )

    else:
        return (
            f"🤔 Вы написали: \"{text[:100]}\"\n\n"
            f"Я не совсем понял ваше сообщение.\n"
            f"Введите /help чтобы увидеть список доступных команд."
        )