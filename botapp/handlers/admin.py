"""
Обработчики команд для роли Администратор.
Права: управление пользователями, точками, городами, назначение супервайзеров.
"""
import logging
from typing import Optional

from ..dispatcher import Event
from ..auth import get_user_by_vk_id, set_user_role, get_or_create_user, assign_user_to_point
from ..services.point_service import (
    create_city,
    list_cities,
    create_point,
    assign_supervisor_to_point,
    assign_supervisor_to_city,
    get_user_point,
)
from ..config import config
from ..command_registry import register_command

logger = logging.getLogger(__name__)


@register_command("add_city", "Добавить город", permission="manage_cities")
async def handle_add_city(event: Event, args: str) -> str:
    """Добавляет новый город."""
    if not args:
        return "❌ Использование: /add_city <название города>"
    success, message, _ = await create_city(args.strip())
    return message


@register_command("cities", "Список городов", permission="manage_cities")
async def handle_cities(event: Event, args: str) -> str:
    """Показывает список городов."""
    cities = await list_cities()
    if not cities:
        return "📭 Города не найдены. Добавьте: /add_city <название>"
    lines = ["🏙️ **Список городов:**\n"]
    for city in cities:
        lines.append(f"• ID {city.id}: **{city.name}**")
    return "\n".join(lines)


@register_command("add_point", "Добавить торговую точку", permission="manage_points")
async def handle_add_point(event: Event, args: str) -> str:
    """
    Добавляет новую торговую точку.
    Формат: /add_point <код> <название> <city_id> [адрес]
    """
    parts = args.strip().split(maxsplit=3)
    if len(parts) < 3:
        return (
            "❌ Использование: /add_point <код> <название> <city_id> [адрес]\n\n"
            "Пример: /add_point PT-001 Магазин на Ленина 1"
        )
    code = parts[0]
    name = parts[1]
    try:
        city_id = int(parts[2])
    except ValueError:
        return "❌ city_id должен быть числом."
    address = parts[3] if len(parts) > 3 else None
    success, message, _ = await create_point(code, name, city_id, address)
    return message


@register_command("set_role", "Сменить роль пользователя", permission="manage_users")
async def handle_set_role(event: Event, args: str) -> str:
    """Изменяет роль пользователя."""
    parts = args.strip().split(maxsplit=1)
    if len(parts) < 2:
        return (
            "❌ Использование: /set_role <vk_id> <admin|supervisor|seller>\n\n"
            "Пример: /set_role 123456789 supervisor"
        )
    try:
        vk_id = int(parts[0])
    except ValueError:
        return "❌ VK ID должен быть числом."
    new_role = parts[1].lower().strip()
    valid_roles = [config.ROLE_ADMIN, config.ROLE_SUPERVISOR, config.ROLE_SELLER]
    if new_role not in valid_roles:
        return f"❌ Недопустимая роль. Допустимые: {', '.join(valid_roles)}"
    success = await set_user_role(vk_id, new_role)
    if not success:
        return f"❌ Пользователь с VK ID {vk_id} не найден. Пусть сначала напишет боту."
    return f"✅ Роль пользователя (VK ID: {vk_id}) изменена на '{new_role}'."


@register_command("user_info", "Информация о пользователе", permission="manage_users")
async def handle_user_info(event: Event, args: str) -> str:
    """Показывает информацию о пользователе."""
    if not args:
        return "❌ Использование: /user_info <vk_id>"
    try:
        vk_id = int(args.strip())
    except ValueError:
        return "❌ VK ID должен быть числом."
    user = await get_user_by_vk_id(vk_id)
    if not user:
        return f"❌ Пользователь с VK ID {vk_id} не найден."
    point = await get_user_point(user.id)
    point_info = f"• Точка: **{point.name}** (ID: {point.id})\n" if point else ""
    role_labels = {
        config.ROLE_ADMIN: "👑 Администратор",
        config.ROLE_SUPERVISOR: "🔍 Супервайзер",
        config.ROLE_SELLER: "🛒 Продавец",
    }
    return (
        f"👤 **Информация о пользователе:**\n\n"
        f"• ID: {user.id}\n"
        f"• VK ID: {user.vk_id}\n"
        f"• Имя: {user.username or '—'}\n"
        f"• Роль: {role_labels.get(user.role, user.role)}\n"
        f"{point_info}"
        f"• Активен: {'✅ Да' if user.is_active else '❌ Нет'}"
    )


@register_command("assign_point", "Назначить супервайзера на точку", permission="assign_supervisors")
async def handle_assign_point(event: Event, args: str) -> str:
    """Назначает супервайзера на точку."""
    parts = args.strip().split()
    if len(parts) < 2:
        return "❌ Использование: /assign_point <supervisor_vk_id> <point_id>"
    try:
        supervisor_vk_id = int(parts[0])
        point_id = int(parts[1])
    except ValueError:
        return "❌ supervisor_vk_id и point_id должны быть числами."
    user = await get_user_by_vk_id(supervisor_vk_id)
    if not user:
        return f"❌ Пользователь с VK ID {supervisor_vk_id} не найден."
    if user.role != config.ROLE_SUPERVISOR:
        return f"❌ Пользователь (VK ID: {supervisor_vk_id}) не является супервайзером."
    success, message = await assign_supervisor_to_point(user.id, point_id)
    return message


@register_command("assign_city", "Назначить супервайзера на все точки города", permission="assign_supervisors")
async def handle_assign_city(event: Event, args: str) -> str:
    """Назначает супервайзера на все точки города."""
    parts = args.strip().split()
    if len(parts) < 2:
        return "❌ Использование: /assign_city <supervisor_vk_id> <city_id>"
    try:
        supervisor_vk_id = int(parts[0])
        city_id = int(parts[1])
    except ValueError:
        return "❌ supervisor_vk_id и city_id должны быть числами."
    user = await get_user_by_vk_id(supervisor_vk_id)
    if not user:
        return f"❌ Пользователь с VK ID {supervisor_vk_id} не найден."
    if user.role != config.ROLE_SUPERVISOR:
        return f"❌ Пользователь (VK ID: {supervisor_vk_id}) не является супервайзером."
    success, message = await assign_supervisor_to_city(user.id, city_id)
    return message


@register_command("assign_user_to_point", "Назначить пользователя на точку", permission="manage_users")
async def handle_assign_user_to_point(event: Event, args: str) -> str:
    """Назначает пользователя (продавца) на торговую точку."""
    parts = args.strip().split()
    if len(parts) < 2:
        return "❌ Использование: /assign_user_to_point <user_vk_id> <point_id>"
    try:
        user_vk_id = int(parts[0])
        point_id = int(parts[1])
    except ValueError:
        return "❌ user_vk_id и point_id должны быть числами."
    user = await get_user_by_vk_id(user_vk_id)
    if not user:
        return f"❌ Пользователь с VK ID {user_vk_id} не найден."
    success, message = await assign_user_to_point(user.id, point_id)
    return message
