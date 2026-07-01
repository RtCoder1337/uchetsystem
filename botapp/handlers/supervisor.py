"""
Обработчики команд для роли Супервайзер.
Права: просмотр точек, управление сменами, коммуникация с продавцами.
"""
import logging
from typing import Optional

from ..dispatcher import Event
from ..auth import get_user_by_vk_id
from ..services.point_service import get_supervisor_points, get_points_by_city
from ..services.shift_service import get_shifts_for_supervisor
from ..config import config
from ..command_registry import register_command

logger = logging.getLogger(__name__)


@register_command("my_points", "Мои точки (по городам)", permission="view_own_points_shifts")
async def handle_my_points(event: Event, args: str) -> str:
    """Показывает точки супервайзера, сгруппированные по городам."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден."
    city_points = await get_supervisor_points(user.id)
    if not city_points:
        return "📭 У вас нет назначенных точек. Обратитесь к администратору."
    lines = ["📍 **Мои точки:**\n"]
    for city, points in city_points:
        lines.append(f"🏙️ **{city.name}:**")
        for point in points:
            assigned = "👤" if point.assigned_user_id else "📌"
            lines.append(f"  {assigned} ID {point.id}: **{point.name}** ({point.code})")
        lines.append("")
    return "\n".join(lines)


@register_command("shifts", "Смены по моим точкам", permission="view_own_points_shifts")
async def handle_supervisor_shifts(event: Event, args: str) -> str:
    """Показывает последние смены по точкам супервайзера."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден."
    shifts = await get_shifts_for_supervisor(user.id, limit=10)
    if not shifts:
        return "📭 Смены не найдены."
    lines = ["📊 **Последние смены:**\n"]
    for shift in shifts:
        status_icon = "🟢 Открыта" if shift.status == config.SHIFT_STATUS_OPEN else "🔴 Закрыта"
        lines.append(
            f"• Смена #{shift.id} | Точка {shift.point_id}\n"
            f"  Статус: {status_icon}\n"
            f"  Начало: {shift.started_at.strftime('%d.%m.%Y %H:%M')}\n"
            f"  Вариация: {shift.variance or '—'} ₽\n"
        )
    return "\n".join(lines)


@register_command("active_shifts", "Активные (открытые) смены", permission="view_own_points_shifts")
async def handle_active_shifts(event: Event, args: str) -> str:
    """Показывает активные (открытые) смены на точках супервайзера."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден."
    shifts = await get_shifts_for_supervisor(user.id, limit=20)
    active = [s for s in shifts if s.status == config.SHIFT_STATUS_OPEN]
    if not active:
        return "✅ На всех точках смены закрыты."
    lines = ["🟢 **Активные смены:**\n"]
    for shift in active:
        lines.append(
            f"• Смена #{shift.id} | Точка {shift.point_id}\n"
            f"  Открыта: {shift.started_at.strftime('%d.%m.%Y %H:%M')}\n"
            f"  Баланс: {shift.start_balance} ₽\n"
        )
    return "\n".join(lines)