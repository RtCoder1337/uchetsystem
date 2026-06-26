"""
Обработчики команд для роли Администратор.
Права: управление пользователями, точками, городами, назначение супервайзеров.
"""
import logging
from typing import Optional

from botapp.dispatcher import Event
from botapp.auth import get_user_by_vk_id, set_user_role, get_or_create_user
from botapp.services.point_service import (
    create_city,
    list_cities,
    create_point,
    assign_supervisor_to_point,
    assign_supervisor_to_city,
)
from botapp.config import config

logger = logging.getLogger(__name__)


async def handle_admin_help(event: Event, args: str) -> str:
    """Справка по командам администратора."""
    return (
        "👑 **Команды администратора:**\n\n"
        "**Города:**\n"
        "🔹 /add_city <название> — добавить город\n"
        "🔹 /cities — список городов\n\n"
        "**Точки:**\n"
        "🔹 /add_point <код> <название> <city_id> [адрес] — добавить точку\n\n"
        "**Пользователи:**\n"
        "🔹 /set_role <vk_id> <admin|supervisor|seller> — сменить роль\n"
        "🔹 /user_info <vk_id> — информация о пользователе\n\n"
        "**Назначения:**\n"
        "🔹 /assign_point <supervisor_vk_id> <point_id> — назначить супервайзера на точку\n"
        "🔹 /assign_city <supervisor_vk_id> <city_id> — назначить супервайзера на весь город"
    )


async def handle_add_city(event: Event, args: str) -> str:
    """Добавляет новый город."""
    if not args:
        return "❌ Использование: /add_city <название города>"

    success, message, _ = await create_city(args.strip())
    return message


async def handle_cities(event: Event, args: str) -> str:
    """Показывает список городов."""
    cities = await list_cities()
    if not cities:
        return "📭 Города не найдены. Добавьте: /add_city <название>"

    lines = ["🏙️ **Список городов:**\n"]
    for city in cities:
        lines.append(f"• ID {city.id}: **{city.name}**")
    return "\n".join(lines)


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
        f"• Активен: {'✅ Да' if user.is_active else '❌ Нет'}"
    )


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

    # Получаем пользователя по VK ID
    user = await get_user_by_vk_id(supervisor_vk_id)
    if not user:
        return f"❌ Пользователь с VK ID {supervisor_vk_id} не найден."

    if user.role != config.ROLE_SUPERVISOR:
        return f"❌ Пользователь (VK ID: {supervisor_vk_id}) не является супервайзером."

    success, message = await assign_supervisor_to_point(user.id, point_id)
    return message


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