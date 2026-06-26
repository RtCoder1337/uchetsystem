"""
Обработчики команд для роли Продавец.
Права: открытие/закрытие смены, загрузка документов, коммуникация.
Подтверждение действий: двойное подтверждение (double confirm).
"""
import logging
from decimal import Decimal
from typing import Optional

from botapp.dispatcher import Event
from botapp.auth import get_user_by_vk_id
from botapp.services.shift_service import (
    open_shift,
    close_shift,
    get_active_shift,
    get_shifts_for_user,
)
from botapp.services.point_service import get_user_point
from botapp.config import config

logger = logging.getLogger(__name__)

# Хранилище состояний подтверждения (двойное подтверждение)
_confirmations: dict = {}


async def handle_seller_help(event: Event, args: str) -> str:
    """Справка по командам продавца."""
    return (
        "🛒 **Команды продавца:**\n\n"
        "🔹 /open_shift [начальный_баланс] — открыть смену\n"
        "🔹 /close_shift <реальный_баланс> — закрыть смену\n"
        "🔹 /my_shift — информация о текущей смене\n"
        "🔹 /my_shifts — история моих смен\n"
        "🔹 /my_point — моя торговая точка\n\n"
        "⚠️ **Важно:**\n"
        "• При открытии и закрытии смены требуется двойное подтверждение\n"
        "• При закрытии смены необходимо прикрепить документ"
    )


async def handle_my_point(event: Event, args: str) -> str:
    """Показывает информацию о точке продавца."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден."

    point = await get_user_point(user.id)
    if not point:
        return "❌ У вас нет привязанной торговой точки. Обратитесь к администратору."

    return (
        f"📍 **Моя торговая точка:**\n\n"
        f"• ID: {point.id}\n"
        f"• Название: **{point.name}**\n"
        f"• Код: {point.code}\n"
        f"• Адрес: {point.address or '—'}\n"
        f"• Статус: {'✅ Активна' if point.is_active else '❌ Неактивна'}"
    )


async def handle_open_shift(event: Event, args: str) -> str:
    """
    Открывает новую смену с двойным подтверждением.
    """
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден."

    point = await get_user_point(user.id)
    if not point:
        return "❌ У вас нет привязанной торговой точки. Обратитесь к администратору."

    start_balance = Decimal("0.00")
    if args:
        try:
            start_balance = Decimal(args.strip().replace(",", "."))
        except Exception:
            pass

    # Второй вызов — подтверждение
    confirmation = _confirmations.get(event.user_id, {})
    if confirmation.get("action") == "open_shift":
        del _confirmations[event.user_id]
        success, message, _ = await open_shift(
            point_id=point.id,
            user_id=user.id,
            start_balance=start_balance,
        )
        return message

    # Первый вызов — запрос подтверждения
    _confirmations[event.user_id] = {
        "action": "open_shift",
        "point_id": point.id,
        "start_balance": start_balance,
    }

    return (
        f"⚠️ **Подтвердите открытие смены**\n\n"
        f"📍 Точка: {point.name} ({point.code})\n"
        f"💰 Начальный баланс: {start_balance} ₽\n\n"
        f"📌 Отправьте эту же команду ещё раз для подтверждения.\n"
        f"Или отправьте /cancel для отмены."
    )


async def handle_close_shift(event: Event, args: str) -> str:
    """
    Закрывает смену с двойным подтверждением.
    Требуется обязательная загрузка документа.
    """
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден."

    point = await get_user_point(user.id)
    if not point:
        return "❌ У вас нет привязанной торговой точки."

    # Ищем активную смену
    active_shift = await get_active_shift(point.id)
    if not active_shift:
        shifts = await get_shifts_for_user(user.id)
        active_shift = next(
            (s for s in shifts if s.status == config.SHIFT_STATUS_OPEN), None
        )
        if not active_shift:
            return "❌ Нет открытых смен. Используйте /open_shift."

    if not args:
        return (
            f"⚠️ **Закрытие смены #{active_shift.id}**\n\n"
            f"Использование: /close_shift <реальный_баланс>\n\n"
            f"Пример: /close_shift 15000.50\n\n"
            f"⚠️ Не забудьте прикрепить документ!"
        )

    try:
        real_balance = Decimal(args.strip().replace(",", "."))
    except Exception:
        return "❌ Некорректный баланс. Введите число (например: 15000.50)."

    # Второй вызов — подтверждение
    confirmation = _confirmations.get(event.user_id, {})
    if confirmation.get("action") == "close_shift":
        del _confirmations[event.user_id]

        if not event.payload.get("document_path"):
            return (
                "❌ Необходимо прикрепить документ при закрытии смены!\n\n"
                "Пожалуйста, отправьте файл вместе с командой /close_shift."
            )

        success, message, _ = await close_shift(
            shift_id=active_shift.id,
            user_id=user.id,
            real_balance=real_balance,
            document_path=event.payload.get("document_path", ""),
            document_name=event.payload.get("document_name", "document"),
        )
        return message

    # Первый вызов — запрос подтверждения
    _confirmations[event.user_id] = {
        "action": "close_shift",
        "shift_id": active_shift.id,
    }

    return (
        f"⚠️ **Подтвердите закрытие смены #{active_shift.id}**\n\n"
        f"📍 Точка: {point.name} ({point.code})\n"
        f"💰 Реальный баланс: {real_balance} ₽\n"
        f"📄 **Не забудьте прикрепить документ!**\n\n"
        f"📌 Отправьте эту же команду ещё раз для подтверждения.\n"
        f"Или отправьте /cancel для отмены."
    )


async def handle_my_shift(event: Event, args: str) -> str:
    """Показывает информацию о текущей смене."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден."

    shifts = await get_shifts_for_user(user.id, limit=5)
    if not shifts:
        return "📭 У вас нет смен."

    active = next(
        (s for s in shifts if s.status == config.SHIFT_STATUS_OPEN), None
    )
    if active:
        return (
            f"🟢 **Текущая смена #{active.id}**\n\n"
            f"• Статус: 🟢 Открыта\n"
            f"• Начало: {active.started_at.strftime('%d.%m.%Y %H:%M')}\n"
            f"• Баланс: {active.start_balance} ₽"
        )

    # Последняя закрытая смена
    last = shifts[0]
    variance_str = (
        "✅ Совпало"
        if last.variance is not None and last.variance == 0
        else (
            f"⚠️ +{abs(last.variance)} ₽"
            if last.variance is not None and last.variance > 0
            else f"⚠️ -{abs(last.variance)} ₽" if last.variance is not None else "—"
        )
    )
    return (
        f"🔴 **Последняя закрытая смена #{last.id}**\n\n"
        f"• Начало: {last.started_at.strftime('%d.%m.%Y %H:%M')}\n"
        f"• Конец: {last.closed_at.strftime('%d.%m.%Y %H:%M') if last.closed_at else '—'}\n"
        f"• Ожидаемый баланс: {last.expected_balance or '—'} ₽\n"
        f"• Реальный баланс: {last.real_balance or '—'} ₽\n"
        f"• Вариация: {variance_str}"
    )


async def handle_my_shifts(event: Event, args: str) -> str:
    """Показывает историю смен."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден."

    shifts = await get_shifts_for_user(user.id, limit=10)
    if not shifts:
        return "📭 У вас нет смен."

    lines = ["📋 **История смен:**\n"]
    for shift in shifts:
        status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
        lines.append(
            f"{status_icon} **Смена #{shift.id}**\n"
            f"  Начало: {shift.started_at.strftime('%d.%m.%Y %H:%M')}\n"
            f"  Вариация: {shift.variance or '—'} ₽\n"
        )

    return "\n".join(lines)


async def handle_cancel(event: Event, args: str) -> str:
    """Отменяет текущее действие."""
    if event.user_id in _confirmations:
        del _confirmations[event.user_id]
        return "✅ Действие отменено."
    return "❌ Нет действий для отмены."