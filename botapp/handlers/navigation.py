"""
Навигационные хендлеры для inline-меню VK бота.
Строят клавиатуры в зависимости от роли пользователя и текущего контекста.
Каждый хендлер — асинхронная функция, возвращающая (текст, клавиатура).
"""

import logging
from typing import Optional, Tuple, Dict, Any

from ..dispatcher import Event
from ..auth import get_user_by_vk_id, RBAC
from ..config import config
from ..session import session_manager
from ..vk_keyboard import VKKeyboard, build_paginated_keyboard, ITEMS_PER_PAGE
from ..services.point_service import (
    list_cities,
    get_supervisor_points,
    get_user_point,
    get_all_supervisors,
    get_all_assignments_grouped,
    get_supervisor_assignments,
    assign_supervisor_to_point,
    assign_supervisor_to_city,
    remove_supervisor_from_point,
    remove_supervisor_from_city,
    get_all_points,
    get_point_by_id,
)
from ..services.shift_service import (
    get_shifts_for_supervisor,
    get_shifts_for_user,
    get_active_shift,
    get_supervisor_points_with_income,
    get_shifts_for_supervisor_by_point,
    get_users_for_supervisor,
    get_user_shifts_for_supervisor,
)

logger = logging.getLogger(__name__)


# =====================================================================
# RBAC: карта команд по ролям (ключи = значения ролей в БД)
# =====================================================================

# Команды, доступные каждой роли
ROLE_COMMANDS: Dict[str, set] = {
    # config.ROLE_ADMIN = "admin"
    "admin": {
        "admin_users", "admin_points", "admin_assignments", "admin_reports",
        "admin_add_user", "admin_add_user_create", "admin_list_users",
        "admin_list_points", "admin_cities", "admin_set_role",
        "admin_assign_city", "admin_assign_points", "admin_view_assignments",
        "admin_remove_assignment", "admin_remove_city_assignments",
        "report_points", "report_users", "report_shifts", "report_collect",
        "point_detail", "user_detail",
        "admin_add_user_choose_role",
        "admin_assign_city_choose_supervisor", "admin_assign_city_confirm",
        "admin_assign_point_choose_supervisor", "admin_assign_point_confirm",
        "admin_delete_user", "admin_delete_user_confirm",
        "admin_set_role_choose_user", "admin_set_role_choose_role",
        "admin_set_role_confirm",
    },
    # config.ROLE_SUPERVISOR = "supervisor"
    "supervisor": {
        "supervisor_main", "supervisor_points_list", "supervisor_users_list",
        "supervisor_add_seller", "supervisor_point_shifts",
        "supervisor_user_shifts", "supervisor_cities", "supervisor_reports",
        "point_actions", "point_shifts", "shift_detail",
        "contact_seller",
    },
    # config.ROLE_SELLER = "seller"
    "seller": {
        "seller_open_shift", "seller_close_shift", "seller_my_shift",
        "seller_contact", "end_chat",
    },
}

# Общие команды для всех ролей
COMMON_COMMANDS: set = {
    "main_menu", "back", "paginate", "confirm", "cancel", "apply_shift",
}


# =====================================================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# =====================================================================

def _get_role_label(role: str) -> str:
    """Возвращает читаемое название роли."""
    labels = {
        config.ROLE_ADMIN: "👑 Администратор",
        config.ROLE_SUPERVISOR: "🔍 Супервайзер",
        config.ROLE_SELLER: "🛒 Продавец",
    }
    return labels.get(role, role)


# =====================================================================
# ПОСТРОИТЕЛИ КЛАВИАТУР
# =====================================================================

def build_admin_main_menu() -> VKKeyboard:
    """Главное меню администратора."""
    kb = VKKeyboard()
    kb.add_callback_row([
        {"text": "👥 Пользователи", "payload": {"cmd": "menu", "menu": "admin_users"}, "color": "primary"},
        {"text": "🏢 Точки продаж", "payload": {"cmd": "menu", "menu": "admin_points"}, "color": "primary"},
    ])
    kb.add_callback_row([
        {"text": "⚙️ Назначения", "payload": {"cmd": "menu", "menu": "admin_assignments"}, "color": "primary"},
        {"text": "📊 Отчёты", "payload": {"cmd": "menu", "menu": "admin_reports"}, "color": "primary"},
    ])
    return kb


def build_admin_users_menu() -> VKKeyboard:
    """Подменю управления пользователями (админ)."""
    kb = VKKeyboard()
    kb.add_callback_button("➕ Добавить пользователя", {"cmd": "admin_add_user"}, color="positive")
    kb.add_callback_button("🔄 Назначить роль", {"cmd": "admin_set_role"}, color="primary")
    kb.add_back_button({"cmd": "menu", "menu": "main"})
    return kb


def build_admin_points_menu() -> VKKeyboard:
    """Подменю управления точками (админ)."""
    kb = VKKeyboard()
    kb.add_callback_button("📋 Список всех точек", {"cmd": "admin_list_points"}, color="primary")
    kb.add_callback_button("🏙️ Города", {"cmd": "admin_cities"}, color="primary")
    kb.add_back_button({"cmd": "menu", "menu": "main"})
    return kb


def build_admin_assignments_menu() -> VKKeyboard:
    """Подменю назначений супервайзеров (админ)."""
    kb = VKKeyboard()
    kb.add_callback_button("🌆 Назначить город", {"cmd": "admin_assign_city"}, color="primary")
    kb.add_callback_button("📍 Назначить точки", {"cmd": "admin_assign_points"}, color="primary")
    kb.add_callback_button("📋 Текущие привязки", {"cmd": "admin_view_assignments"}, color="primary")
    kb.add_back_button({"cmd": "menu", "menu": "main"})
    return kb


def build_supervisor_cities_menu(cities_data: list) -> VKKeyboard:
    """Меню выбора города для супервайзера."""
    kb = VKKeyboard()
    
    # If too many cities, need pagination - but this function doesn't have page param
    # For now, limit to safe amount or use pagination in the handler
    items_to_show = cities_data[:ITEMS_PER_PAGE - 3] if len(cities_data) > ITEMS_PER_PAGE - 3 else cities_data
    
    for city, _ in items_to_show:
        kb.add_callback_button(
            f"🏙️ {city.name}",
            {"cmd": "menu", "menu": "supervisor_points", "city_id": city.id},
            color="primary"
        )
    kb.add_callback_button(
        "📊 Мои отчёты",
        {"cmd": "menu", "menu": "supervisor_reports"},
        color="secondary"
    )
    kb.add_callback_button(
        "➕ Добавить продавца",
        {"cmd": "supervisor_add_seller"},
        color="positive"
    )
    kb.add_main_menu_button()
    return kb


def build_supervisor_points_menu(cities_data: list, selected_city_id: int) -> VKKeyboard:
    """Меню списка точек в выбранном городе для супервайзера."""
    kb = VKKeyboard()
    
    # Collect points for selected city
    points_to_show = []
    for city, points in cities_data:
        if city.id == selected_city_id:
            points_to_show = points[:ITEMS_PER_PAGE - 3]  # Leave room for back + main_menu
            break
    
    for point in points_to_show:
        kb.add_callback_button(
            f"📍 {point.name}",
            {"cmd": "menu", "menu": "point_actions", "point_id": point.id},
            color="primary"
        )
    kb.add_back_button({"cmd": "menu", "menu": "main"})
    kb.add_main_menu_button()
    return kb


def build_point_actions_menu(point_id: int, point_name: str) -> VKKeyboard:
    """Меню действий с выбранной точкой."""
    kb = VKKeyboard()
    kb.add_callback_button(
        "📅 История смен",
        {"cmd": "point_shifts", "point_id": point_id},
        color="primary"
    )
    kb.add_callback_button(
        "💬 Написать продавцу",
        {"cmd": "contact_seller", "point_id": point_id},
        color="primary"
    )
    kb.add_back_button({"cmd": "back"})
    kb.add_main_menu_button()
    return kb


def build_seller_main_menu(has_open_shift: bool) -> VKKeyboard:
    """Главное меню продавца."""
    kb = VKKeyboard()
    if has_open_shift:
        kb.add_callback_button("🔴 Закрыть смену", {"cmd": "seller_close_shift"}, color="negative")
        kb.add_callback_button("📄 Моя смена", {"cmd": "seller_my_shift"}, color="primary")
    else:
        kb.add_callback_button("🟢 Открыть смену", {"cmd": "seller_open_shift"}, color="positive")
    kb.add_callback_button("💬 Супервайзеру", {"cmd": "seller_contact"}, color="secondary")
    return kb


def build_confirm_menu(action: str, text: str, data: Optional[dict] = None) -> Tuple[str, dict]:
    """Строит диалог подтверждения с inline-кнопками Да/Нет.
    Возвращает (текст сообщения, объект клавиатуры)."""
    kb = VKKeyboard()
    kb.add_confirm_buttons(action, data)
    return text, kb.get_keyboard()


def build_back_menu(back_payload: Optional[dict] = None) -> VKKeyboard:
    """Кнопка «Назад» (для случаев, когда нужно только это)."""
    kb = VKKeyboard()
    kb.add_back_button(back_payload)
    return kb


# =====================================================================
# НОВЫЕ ПОСТРОИТЕЛИ КЛАВИАТУР ДЛЯ СУПЕРВАЙЗЕРА
# =====================================================================

def build_supervisor_main_menu() -> VKKeyboard:
    """Главное меню супервайзера с кнопками Точки и Пользователи."""
    kb = VKKeyboard()
    kb.add_callback_row([
        {"text": "📍 Точки", "payload": {"cmd": "supervisor_points_list"}, "color": "primary"},
        {"text": "👥 Пользователи", "payload": {"cmd": "supervisor_users_list"}, "color": "primary"},
    ])
    kb.add_callback_button(
        "📊 Мои отчёты",
        {"cmd": "menu", "menu": "supervisor_reports"},
        color="secondary"
    )
    kb.add_callback_button(
        "➕ Добавить продавца",
        {"cmd": "supervisor_add_seller"},
        color="positive"
    )
    return kb


def _point_to_button(item) -> Dict[str, Any]:
    """Преобразует (Point, Decimal) в словарь кнопки."""
    point, total_income = item
    income_str = f"{total_income:.2f} ₽" if total_income else "0 ₽"
    return {
        "text": f"📍 {point.name} — 💰 {income_str}",
        "payload": {"cmd": "supervisor_point_shifts", "point_id": point.id},
        "color": "primary",
    }


def _user_to_button(user) -> Dict[str, Any]:
    """Преобразует User в словарь кнопки."""
    return {
        "text": f"👤 {user.username or f'ID {user.vk_id}'}",
        "payload": {"cmd": "supervisor_user_shifts", "user_id": user.id},
        "color": "primary",
    }


def _shift_to_button(point_id: int):
    """Фабрика: преобразует смену в словарь кнопки."""
    def converter(shift):
        status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
        date_str = shift.started_at.strftime("%d.%m %H:%M")
        sales = shift.total_sales or 0
        return {
            "text": f"{status_icon} #{shift.id} от {date_str} — 💰 {sales} ₽",
            "payload": {"cmd": "shift_detail", "shift_id": shift.id, "point_id": point_id},
            "color": "primary",
        }
    return converter


def build_supervisor_points_list_menu(points_with_income: list, current_page: int = 0) -> dict:
    """Список точек супервайзера с доходом (с пагинацией, если >10)."""
    page_label, total_pages, kb = build_paginated_keyboard(
        items=points_with_income,
        item_to_button=_point_to_button,
        base_payload={"origin_cmd": "supervisor_points_list", "page": 0},
        current_page=current_page,
        back_payload={"cmd": "supervisor_main"},
    )
    return kb


def build_supervisor_users_list_menu(users: list, current_page: int = 0) -> dict:
    """Список пользователей для супервайзера (с пагинацией, если >10)."""
    page_label, total_pages, kb = build_paginated_keyboard(
        items=users,
        item_to_button=_user_to_button,
        base_payload={"origin_cmd": "supervisor_users_list", "page": 0},
        current_page=current_page,
        back_payload={"cmd": "supervisor_main"},
    )
    return kb


def build_supervisor_point_shifts_menu(shifts: list, total_income, point_name: str, point_id: int, current_page: int = 0) -> dict:
    """Меню со сменами точки и общим доходом (с пагинацией, если >10)."""
    page_label, total_pages, kb = build_paginated_keyboard(
        items=shifts,
        item_to_button=_shift_to_button(point_id),
        base_payload={"origin_cmd": "supervisor_point_shifts", "point_id": point_id, "page": 0},
        current_page=current_page,
        back_payload={"cmd": "supervisor_points_list"},
        main_menu=False,  # добавляется вручную
    )
    return kb


def build_supervisor_user_shifts_menu(shifts: list, total_revenue, username: str, user_id: int, current_page: int = 0) -> dict:
    """Меню со сменами пользователя и общей выручкой (с пагинацией, если >10)."""
    page_label, total_pages, kb = build_paginated_keyboard(
        items=shifts,
        item_to_button=_shift_to_button(user_id),
        base_payload={"origin_cmd": "supervisor_user_shifts", "user_id": user_id, "page": 0},
        current_page=current_page,
        back_payload={"cmd": "supervisor_users_list"},
        main_menu=False,
    )
    return kb


# =====================================================================
# ХЕНДЛЕРЫ МЕНЮ
# =====================================================================

async def handle_main_menu(event: Event) -> Tuple[str, Optional[dict]]:
    """
    Главное меню в зависимости от роли пользователя.
    Вызывается по /start или callback cmd=main_menu.
    """
    session = session_manager.get_session(event.user_id)
    session.clear_navigation()
    session.clear_pending()

    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return (
            "👋 Добро пожаловать!\n\n"
            "❌ Вы не зарегистрированы в системе.\n"
            "Обратитесь к супервайзеру или администратору для добавления.",
            None
        )

    # Если пользователь не активен (ожидает заявку) — показываем кнопку подачи заявки
    if not user.is_active:
        kb = VKKeyboard()
        kb.add_callback_button("📝 Подать заявку", {"cmd": "apply_shift"}, color="positive")
        return (
            "👋 **Добро пожаловать!**\n\n"
            "⏳ Ваша заявка ожидает одобрения.\n"
            "Нажмите «📝 Подать заявку» для активации аккаунта.",
            kb.get_keyboard()
        )

    role_label = _get_role_label(user.role)

    if user.role == config.ROLE_ADMIN:
        kb = build_admin_main_menu()
        return (
            f"👋 **Главное меню**\n\n"
            f"Роль: {role_label}\n\n"
            f"Выберите раздел:",
            kb.get_keyboard()
        )

    elif user.role == config.ROLE_SUPERVISOR:
        # Новое главное меню супервайзера с кнопками Точки и Пользователи
        session.push_menu("supervisor_main")
        kb = build_supervisor_main_menu()
        return (
            f"👋 **Главное меню**\n\n"
            f"Роль: {role_label}\n\n"
            f"Выберите раздел:",
            kb.get_keyboard()
        )

    elif user.role == config.ROLE_SELLER:
        point = await get_user_point(user.id)
        active_shift = None
        if point:
            active_shift = await get_active_shift(point.id)

        kb = build_seller_main_menu(active_shift is not None)
        point_info = f"📍 Точка: {point.name}" if point else "❌ Точка не назначена"
        return (
            f"👋 **Главное меню**\n\n"
            f"Роль: {role_label}\n"
            f"{point_info}",
            kb.get_keyboard()
        )

    return "Роль не определена.", None


async def handle_admin_users_menu(event: Event) -> Tuple[str, Optional[dict]]:
    """Меню управления пользователями (админ)."""
    session = session_manager.get_session(event.user_id)
    session.push_menu("admin_users")
    session_manager.set_awaiting_text(event.user_id, None)

    kb = build_admin_users_menu()
    return (
        "👥 **Управление пользователями**\n\n"
        "Выберите действие:",
        kb.get_keyboard()
    )


async def handle_admin_points_menu(event: Event) -> Tuple[str, Optional[dict]]:
    """Меню управления точками (админ)."""
    session = session_manager.get_session(event.user_id)
    session.push_menu("admin_points")

    kb = build_admin_points_menu()
    return (
        "🏢 **Управление точками продаж**\n\n"
        "Выберите действие:",
        kb.get_keyboard()
    )


async def handle_admin_assignments_menu(event: Event) -> Tuple[str, Optional[dict]]:
    """Меню назначений супервайзеров (админ)."""
    session = session_manager.get_session(event.user_id)
    session.push_menu("admin_assignments")

    kb = build_admin_assignments_menu()
    return (
        "⚙️ **Назначения супервайзеров**\n\n"
        "Выберите действие:",
        kb.get_keyboard()
    )


def build_admin_reports_menu() -> VKKeyboard:
    """Меню отчётов администратора."""
    kb = VKKeyboard()
    kb.add_callback_button("📍 По точкам", {"cmd": "report_points"}, color="primary")
    kb.add_callback_button("👥 По пользователям", {"cmd": "report_users"}, color="primary")
    kb.add_callback_button("📅 По сменам", {"cmd": "report_shifts"}, color="primary")
    kb.add_callback_button("🔄 Обновить из МойСклад", {"cmd": "report_collect"}, color="secondary")
    kb.add_back_button({"cmd": "menu", "menu": "main"})
    return kb


async def handle_admin_reports_menu(event: Event) -> Tuple[str, Optional[dict]]:
    """Меню отчётов для администратора."""
    session = session_manager.get_session(event.user_id)
    session.push_menu("admin_reports")

    kb = build_admin_reports_menu()
    return (
        "📊 **Отчёты и аналитика**\n\n"
        "Выберите тип отчёта:",
        kb.get_keyboard()
    )


async def handle_report_points(event: Event) -> Tuple[str, Optional[dict]]:
    """Список всех точек с общей выручкой за все смены (админ). Без inline-кнопок для каждой точки,
    т.к. VK API ограничивает количество строк в клавиатуре (макс. 10 для inline)."""
    from ..services.point_service import get_all_points
    from ..services.shift_service import get_point_total_profit

    points = await get_all_points()
    if not points:
        return "📭 Точки не найдены.", build_back_menu().get_keyboard()

    lines = ["📍 **Все торговые точки (общая выручка):**\n"]
    for point in points:
        total_profit = await get_point_total_profit(point.id)
        lines.append(f"• **{point.name}** — 💰 {total_profit:.2f} ₽")

    kb = VKKeyboard()
    kb.add_back_button({"cmd": "menu", "menu": "admin_reports"})
    kb.add_main_menu_button()

    return "\n".join(lines), kb.get_keyboard()


async def handle_report_users(event: Event) -> Tuple[str, Optional[dict]]:
    """Список всех пользователей (админ)."""
    from ..services.point_service import get_all_users
    from ..services.shift_service import get_shifts_for_user
    from ..services.point_service import get_user_point

    users = await get_all_users()
    if not users:
        return "📭 Пользователи не найдены.", build_back_menu().get_keyboard()

    role_labels = {
        config.ROLE_ADMIN: "👑",
        config.ROLE_SUPERVISOR: "🔍",
        config.ROLE_SELLER: "🛒",
    }

    page = event.payload.get("page", 0)
    
    # Определяем, куда возвращаться: из Users меню или Reports
    cmd = event.payload.get("cmd", "")
    if cmd == "admin_list_users":
        back_menu = "admin_users"
    else:
        back_menu = "admin_reports"

    def user_to_button(user) -> Dict[str, Any]:
        icon = role_labels.get(user.role, "❓")
        return {
            "text": f"{icon} {user.username}",
            "payload": {"cmd": "user_detail", "user_id": user.id},
            "color": "primary",
        }

    page_label, total_pages, kb = build_paginated_keyboard(
        items=users,
        item_to_button=user_to_button,
        base_payload={"origin_cmd": "admin_list_users", "page": 0},
        current_page=page,
        back_payload={"cmd": "menu", "menu": back_menu},
    )

    lines = [f"👥 **Все пользователи:**{page_label}\n"]
    start_idx = page * ITEMS_PER_PAGE
    end_idx = start_idx + ITEMS_PER_PAGE
    page_users = users[start_idx:end_idx]
    
    for user in page_users:
        icon = role_labels.get(user.role, "❓")
        point = await get_user_point(user.id)
        point_name = f" @ {point.name}" if point else ""
        lines.append(f"{icon} **{user.username}** (ID {user.vk_id}){point_name}")

    return "\n".join(lines), kb


async def handle_report_shifts(event: Event) -> Tuple[str, Optional[dict]]:
    """Сводка по всем сменам (админ)."""
    from ..services.shift_service import get_shift_stats, get_all_shifts

    stats = await get_shift_stats()
    shifts = await get_all_shifts(limit=5)

    text = (
        f"📅 **Сводка по сменам**\n\n"
        f"┌ Всего смен: {stats['total']}\n"
        f"├ Открыто: 🟢 {stats['open']}\n"
        f"├ Закрыто: 🔴 {stats['closed']}\n"
        f"└ Всего продаж: 💰 {stats['total_sales']:.2f} ₽\n\n"
    )

    if shifts:
        text += "**Последние смены:**\n"
        for shift in shifts:
            status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
            date_str = shift.started_at.strftime("%d.%m %H:%M")
            text += f"{status_icon} Смена #{shift.id} — {date_str}\n"

    kb = VKKeyboard()
    kb.add_back_button({"cmd": "menu", "menu": "admin_reports"})
    kb.add_main_menu_button()

    return text, kb.get_keyboard()


async def handle_point_detail(event: Event, point_id: int) -> Tuple[str, Optional[dict]]:
    """Детальная информация о точке (админ/супервайзер)."""
    from ..services.point_service import get_point_by_id
    from ..services.shift_service import get_shifts_for_point
    from ..database import async_session_factory
    from ..models.city import City
    from sqlalchemy import select

    point = await get_point_by_id(point_id)
    if not point:
        return "❌ Точка не найдена.", None

    # Город
    async with async_session_factory() as session:
        r = await session.execute(select(City).where(City.id == point.city_id))
        city = r.scalar_one_or_none()
    city_name = city.name if city else "—"

    shifts = await get_shifts_for_point(point_id, limit=3)
    total_sales = sum(s.total_sales or 0 for s in shifts)

    text = (
        f"📍 **{point.name}**\n\n"
        f"┌ Город: {city_name}\n"
        f"├ Код: {point.code}\n"
        f"├ Адрес: {point.address or '—'}\n"
        f"├ Активна: {'✅' if point.is_active else '❌'}\n"
        f"└ Продажи (посл. 3): 💰 {total_sales:.2f} ₽\n\n"
    )

    kb = VKKeyboard()
    if shifts:
        text += "**Последние смены:**\n"
        for shift in shifts:
            status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
            date_str = shift.started_at.strftime("%d.%m %H:%M")
            sales = shift.total_sales or 0
            text += f"{status_icon} #{shift.id} от {date_str} — 💰 {sales} ₽\n"
            kb.add_callback_button(
                f"Смена #{shift.id} от {date_str}",
                {"cmd": "shift_detail", "shift_id": shift.id, "point_id": point_id},
                color="primary"
            )

    kb.add_back_button({"cmd": "menu", "menu": "admin_points"})
    kb.add_main_menu_button()

    return text, kb.get_keyboard()


async def handle_user_detail(event: Event, user_id: int) -> Tuple[str, Optional[dict]]:
    """Детальная информация о пользователе (админ)."""
    from ..auth import get_user_by_vk_id as get_user
    from ..services.point_service import get_user_point
    from ..services.shift_service import get_shifts_for_user
    from ..models.user import User

    user = await get_user(user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    role_labels = {
        config.ROLE_ADMIN: "👑 Администратор",
        config.ROLE_SUPERVISOR: "🔍 Супервайзер",
        config.ROLE_SELLER: "🛒 Продавец",
    }

    point = await get_user_point(user.id)
    shifts = await get_shifts_for_user(user.id, limit=3)
    total_income = sum(s.total_sales or 0 for s in shifts)

    point_name = point.name if point else "—"
    role_name = role_labels.get(user.role, user.role)

    text = (
        f"👤 **{user.username}**\n\n"
        f"┌ ID: {user.id}\n"
        f"├ VK ID: {user.vk_id}\n"
        f"├ Роль: {role_name}\n"
        f"├ Точка: {point_name}\n"
        f"└ Доход (посл. 3 смены): 💰 {total_income:.2f} ₽\n\n"
    )

    kb = VKKeyboard()
    if shifts:
        text += "**Последние смены:**\n"
        for shift in shifts:
            status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
            date_str = shift.started_at.strftime("%d.%m %H:%M")
            sales = shift.total_sales or 0
            text += f"{status_icon} #{shift.id} от {date_str} — 💰 {sales} ₽\n"
            kb.add_callback_button(
                f"Смена #{shift.id} от {date_str}",
                {"cmd": "shift_detail", "shift_id": shift.id},
                color="primary"
            )

    kb.add_callback_button(
        "🗑️ Удалить пользователя",
        {"cmd": "admin_delete_user", "user_id": user.id, "vk_id": user.vk_id},
        color="negative"
    )
    kb.add_back_button({"cmd": "menu", "menu": "admin_users"})
    kb.add_main_menu_button()

    return text, kb.get_keyboard()


async def handle_report_collect(event: Event) -> Tuple[str, Optional[dict]]:
    """Ручной запуск сбора данных из МойСклад."""
    from myskladapi.scheduler import daily_moysklad_collect

    kb = VKKeyboard()
    kb.add_back_button({"cmd": "menu", "menu": "admin_reports"})
    kb.add_main_menu_button()

    try:
        saved = await daily_moysklad_collect()
        if saved > 0:
            return (
                f"✅ Сбор данных из МойСклад завершён.\n"
                f"Сохранено {saved} новых записей.",
                kb.get_keyboard()
            )
        else:
            return (
                "ℹ️ Новых данных нет (все уже собраны).",
                kb.get_keyboard()
            )
    except Exception as e:
        logger.error(f"Ошибка ручного сбора: {e}")
        return (
            f"❌ Ошибка сбора данных: {e}",
            kb.get_keyboard()
        )


async def handle_supervisor_cities(event: Event) -> Tuple[str, Optional[dict]]:
    """Показать список городов для супервайзера."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    city_points = await get_supervisor_points(user.id)
    if not city_points:
        return "📭 У вас нет назначенных точек.", None

    session = session_manager.get_session(event.user_id)
    session.push_menu("supervisor_cities")

    kb = build_supervisor_cities_menu(city_points)
    return (
        "🏙️ **Выберите город:**",
        kb.get_keyboard()
    )


async def handle_supervisor_points(event: Event, city_id: int) -> Tuple[str, Optional[dict]]:
    """Показать список точек в выбранном городе (супервайзер)."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    city_points = await get_supervisor_points(user.id)
    if not city_points:
        return "📭 Нет точек.", None

    session = session_manager.get_session(event.user_id)
    session.selected_city_id = city_id
    session.push_menu("supervisor_points")

    kb = build_supervisor_points_menu(city_points, city_id)

    # Найти имя города
    city_name = next((c.name for c, _ in city_points if c.id == city_id), f"ID {city_id}")

    return (
        f"📍 **Точки в {city_name}:**\n\n"
        f"Выберите точку для просмотра:",
        kb.get_keyboard()
    )


async def handle_point_actions(event: Event, point_id: int) -> Tuple[str, Optional[dict]]:
    """Меню действий с выбранной точкой."""
    session = session_manager.get_session(event.user_id)
    session.selected_point_id = point_id
    session.push_menu("point_actions")

    # Получаем название точки
    from ..models.point import Point
    from ..database import async_session_factory
    from sqlalchemy import select

    async with async_session_factory() as db_session:
        result = await db_session.execute(select(Point).where(Point.id == point_id))
        point = result.scalar_one_or_none()

    point_name = point.name if point else f"Точка ID {point_id}"

    kb = build_point_actions_menu(point_id, point_name)
    return (
        f"📍 **{point_name}**\n\n"
        f"Выберите действие:",
        kb.get_keyboard()
    )


async def handle_point_shifts(event: Event, point_id: int) -> Tuple[str, Optional[dict]]:
    """Показать историю смен для точки (супервайзер/админ)."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    shifts = await get_shifts_for_supervisor(user.id, limit=10)
    session = session_manager.get_session(event.user_id)

    # Фильтруем смены по точке
    point_shifts = [s for s in shifts if s.point_id == point_id]

    if not point_shifts:
        return (
            f"📭 Смен для этой точки не найдено.",
            build_back_menu({"cmd": "menu", "menu": "point_actions", "point_id": point_id}).get_keyboard()
        )

    page = event.payload.get("page", 0)
    
    def shift_to_button(shift) -> Dict[str, Any]:
        status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
        date_str = shift.started_at.strftime("%d.%m %H:%M")
        return {
            "text": f"{status_icon} #{shift.id} от {date_str}",
            "payload": {"cmd": "shift_detail", "shift_id": shift.id, "point_id": point_id},
            "color": "primary",
        }

    page_label, total_pages, kb = build_paginated_keyboard(
        items=point_shifts,
        item_to_button=shift_to_button,
        base_payload={"origin_cmd": "point_shifts", "point_id": point_id, "page": 0},
        current_page=page,
        back_payload={"cmd": "menu", "menu": "point_actions", "point_id": point_id},
        main_menu=True,
    )

    lines = [f"📅 **История смен:**{page_label}\n"]
    start_idx = page * ITEMS_PER_PAGE
    end_idx = start_idx + ITEMS_PER_PAGE
    page_shifts = point_shifts[start_idx:end_idx]
    
    for shift in page_shifts:
        status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
        date_str = shift.started_at.strftime("%d.%m %H:%M")
        lines.append(f"{status_icon} **Смена #{shift.id}** — {date_str}")

    return "\n".join(lines), kb


async def handle_shift_detail(event: Event, shift_id: int) -> Tuple[str, Optional[dict]]:
    """Показать детали смены (Z-отчёт)."""
    from ..database import async_session_factory
    from ..models.shift import SalesShift
    from sqlalchemy import select

    async with async_session_factory() as db_session:
        result = await db_session.execute(select(SalesShift).where(SalesShift.id == shift_id))
        shift = result.scalar_one_or_none()

    if not shift:
        return "❌ Смена не найдена.", None

    status_str = "🟢 Открыта" if shift.status == config.SHIFT_STATUS_OPEN else "🔴 Закрыта"
    variance_str = f"{shift.variance} ₽" if shift.variance is not None else "—"
    if shift.variance is not None and shift.variance == 0:
        variance_str = "✅ 0 ₽"
    elif shift.variance is not None and shift.variance > 0:
        variance_str = f"⚠️ +{abs(shift.variance)} ₽"
    elif shift.variance is not None and shift.variance < 0:
        variance_str = f"⚠️ -{abs(shift.variance)} ₽"

    closed_at_str = shift.closed_at.strftime("%d.%m.%Y %H:%M") if shift.closed_at else "—"

    # Название точки
    from ..database import async_session_factory as db_session_factory
    from ..models.point import Point
    from sqlalchemy import select
    async with db_session_factory() as db_s:
        r = await db_s.execute(select(Point).where(Point.id == shift.point_id))
        p = r.scalar_one_or_none()
        point_name = p.name if p else f"ID {shift.point_id}"

    text = (
        f"📄 **Z-отчёт смены #{shift.id}**\n\n"
        f"┌ Статус: {status_str}\n"
        f"├ Точка: {point_name}\n"
        f"├ Продавец: {shift.user_id or 'МойСклад'}\n"
        f"├ Начало: {shift.started_at.strftime('%d.%m.%Y %H:%M')}\n"
        f"├ Конец: {closed_at_str}\n"
        f"├ Начальный баланс: {shift.start_balance} ₽\n"
        f"├ Продажи: {shift.total_sales or 0} ₽\n"
        f"├ Возвраты: {shift.total_returns or 0} ₽\n"
        f"├ Наличные: {shift.proceeds_cash or 0} ₽\n"
        f"├ Безналичные: {shift.proceeds_no_cash or 0} ₽\n"
        f"├ Ожидаемый баланс: {shift.expected_balance or '—'} ₽\n"
        f"├ Реальный баланс: {shift.real_balance or '—'} ₽\n"
        f"└ Вариация: {variance_str}\n"
    )

    if shift.documents:
        doc = shift.documents[0]
        text += f"\n📎 Документ: {doc.file_name}"

    session = session_manager.get_session(event.user_id)
    session.selected_shift_id = shift_id
    session.push_menu("shift_detail")

    point_id = event.payload.get("point_id") if hasattr(event, 'payload') else None
    back_payload = {"cmd": "point_shifts", "point_id": point_id} if point_id else {"cmd": "back"}
    kb = VKKeyboard()
    kb.add_back_button(back_payload)
    kb.add_main_menu_button()

    return text, kb.get_keyboard()


async def handle_seller_open_shift(event: Event) -> Tuple[str, Optional[dict]]:
    """Запрос на открытие смены (продавец). Показывает подтверждение."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    from ..services.point_service import get_user_point
    point = await get_user_point(user.id)
    if not point:
        return "❌ У вас нет привязанной точки. Обратитесь к администратору.", None

    active = await get_active_shift(point.id)
    if active:
        return f"🟢 Уже есть открытая смена #{active.id}. Закройте её сначала.", None

    session = session_manager.get_session(event.user_id)
    session_manager.set_pending_action(event.user_id, "open_shift", {"point_id": point.id})
    session.push_menu("confirm_open")

    kb = VKKeyboard()
    kb.add_confirm_buttons("open_shift", {"point_id": point.id})
    kb.add_main_menu_button()

    return (
        f"⚠️ **Подтвердите открытие смены**\n\n"
        f"📍 Точка: {point.name}\n"
        f"🏙️ Город: {point.city_id}\n\n"
        f"Вы уверены, что хотите открыть смену?",
        kb.get_keyboard()
    )


async def handle_confirm_open_shift(event: Event) -> Tuple[str, Optional[dict]]:
    """Подтверждение открытия смены (нажал «Да»)."""
    from decimal import Decimal
    from ..services.shift_service import open_shift

    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    session = session_manager.get_session(event.user_id)
    point_id = session.pending_data.get("point_id")

    if not point_id:
        return "❌ Ошибка: точка не выбрана.", None

    session.clear_pending()
    session.clear_navigation()

    success, message, shift = await open_shift(
        point_id=point_id,
        user_id=user.id,
        start_balance=Decimal("0.00"),
    )

    if success and shift:
        kb = VKKeyboard()
        kb.add_main_menu_button()
        return message, kb.get_keyboard()
    return message, None


async def handle_seller_close_shift(event: Event) -> Tuple[str, Optional[dict]]:
    """Запрос на закрытие смены (продавец). Показывает подтверждение."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    from ..services.point_service import get_user_point
    point = await get_user_point(user.id)
    if not point:
        return "❌ У вас нет привязанной точки.", None

    active = await get_active_shift(point.id)
    if not active:
        return "❌ Нет открытых смен. Используйте «Открыть смену».", None

    session = session_manager.get_session(event.user_id)
    session_manager.set_pending_action(event.user_id, "close_shift", {
        "shift_id": active.id,
        "point_id": point.id,
    })
    session.push_menu("confirm_close")

    kb = VKKeyboard()
    kb.add_confirm_buttons("close_shift", {"shift_id": active.id})
    kb.add_main_menu_button()

    return (
        f"⚠️ **Подтвердите закрытие смены #{active.id}**\n\n"
        f"📍 Точка: {point.name}\n"
        f"🕐 Открыта: {active.started_at.strftime('%d.%m.%Y %H:%M')}\n"
        f"💰 Баланс: {active.start_balance} ₽\n\n"
        f"Вы уверены, что хотите закрыть смену?",
        kb.get_keyboard()
    )


async def handle_confirm_close_shift(event: Event) -> Tuple[str, Optional[dict]]:
    """Подтверждение закрытия смены (нажал «Да»). Теперь нужно ввести баланс."""
    session = session_manager.get_session(event.user_id)
    shift_id = session.pending_data.get("shift_id")

    if not shift_id:
        return "❌ Ошибка: смена не выбрана.", None

    # Меняем режим — ждём ввод баланса
    session_manager.set_awaiting_text(event.user_id, "close_shift_balance")
    session.pending_data["shift_id"] = shift_id

    return (
        f"📝 **Закрытие смены #{shift_id}**\n\n"
        f"Введите **реальный баланс** кассы (число):\n"
        f"Пример: 15000.50\n\n"
        f"Или нажмите /cancel для отмены.",
        None  # Убираем клавиатуру — ждём текст
    )


async def handle_supervisor_reports(event: Event) -> Tuple[str, Optional[dict]]:
    """Сводный отчёт для супервайзера."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    shifts = await get_shifts_for_supervisor(user.id, limit=5)
    if not shifts:
        return (
            "📊 По вашим точкам пока нет смен.",
            build_back_menu().get_keyboard()
        )

    lines = ["📊 **Последние смены по всем точкам:**\n"]
    for shift in shifts:
        status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
        date_str = shift.started_at.strftime("%d.%m %H:%M")
        lines.append(f"{status_icon} Точка {shift.point_id} | Смена #{shift.id} от {date_str}")

    kb = VKKeyboard()
    kb.add_back_button({"cmd": "menu", "menu": "main"})
    kb.add_main_menu_button()

    return "\n".join(lines), kb.get_keyboard()


async def handle_seller_my_shift(event: Event) -> Tuple[str, Optional[dict]]:
    """Показать последнюю смену продавца."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    shifts = await get_shifts_for_user(user.id, limit=1)
    if not shifts:
        return (
            "📭 У вас нет смен.",
            build_seller_main_menu(False).get_keyboard()
        )

    shift = shifts[0]
    status_str = "🟢 Открыта" if shift.status == config.SHIFT_STATUS_OPEN else "🔴 Закрыта"
    variance_str = f"{shift.variance} ₽" if shift.variance is not None else "—"

    text = (
        f"📄 **Смена #{shift.id}**\n\n"
        f"📊 Статус: {status_str}\n"
        f"🕐 Начало: {shift.started_at.strftime('%d.%m.%Y %H:%M')}\n"
        f"💰 Начальный баланс: {shift.start_balance} ₽\n"
        f"📉 Вариация: {variance_str}"
    )

    kb = build_seller_main_menu(shift.status == config.SHIFT_STATUS_OPEN)
    return text, kb.get_keyboard()


# =====================================================================
# НОВЫЕ ХЕНДЛЕРЫ ДЛЯ ГЛАВНОГО МЕНЮ СУПЕРВАЙЗЕРА
# =====================================================================

async def handle_supervisor_main_menu(event: Event) -> Tuple[str, Optional[dict]]:
    """Главное меню супервайзера (Точки / Пользователи)."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    session = session_manager.get_session(event.user_id)
    session.push_menu("supervisor_main")
    session_manager.set_awaiting_text(event.user_id, None)

    kb = build_supervisor_main_menu()
    return (
        f"👋 **Главное меню**\n\n"
        f"Роль: {_get_role_label(user.role)}\n\n"
        f"Выберите раздел:",
        kb.get_keyboard()
    )


async def handle_supervisor_points_list(event: Event) -> Tuple[str, Optional[dict]]:
    """Показывает список всех точек супервайзера с общим доходом."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    points_with_income = await get_supervisor_points_with_income(user.id)
    if not points_with_income:
        return (
            "📭 У вас нет привязанных точек.\n\nОбратитесь к администратору.",
            build_back_menu({"cmd": "supervisor_main"}).get_keyboard()
        )

    session = session_manager.get_session(event.user_id)
    session.push_menu("supervisor_points_list")

    lines = ["📍 **Мои точки:**\n"]
    for point, total_income in points_with_income:
        income_str = f"{total_income:.2f} ₽" if total_income else "0 ₽"
        lines.append(f"• **{point.name}** — 💰 {income_str}")

    kb = build_supervisor_points_list_menu(points_with_income)
    return "\n".join(lines), kb


async def handle_supervisor_point_shifts(event: Event, point_id: int) -> Tuple[str, Optional[dict]]:
    """Показывает историю смен по конкретной точке + общий доход."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    shifts, total_income = await get_shifts_for_supervisor_by_point(user.id, point_id)

    # Название точки
    from ..services.point_service import get_point_by_id
    point = await get_point_by_id(point_id)
    point_name = point.name if point else f"Точка ID {point_id}"

    if not shifts:
        return (
            f"📍 **{point_name}**\n\n"
            f"📭 Смен для этой точки не найдено.\n"
            f"💰 Общий доход: 0 ₽",
            build_back_menu({"cmd": "supervisor_points_list"}).get_keyboard()
        )

    session = session_manager.get_session(event.user_id)
    session.push_menu("supervisor_point_shifts")

    lines = [
        f"📍 **{point_name}**\n",
        f"💰 **Общий доход:** {total_income:.2f} ₽\n",
        f"📅 **История смен:**\n",
    ]
    for shift in shifts:
        status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
        date_str = shift.started_at.strftime("%d.%m.%Y %H:%M")
        sales = shift.total_sales or 0
        lines.append(f"{status_icon} #{shift.id} от {date_str} — 💰 {sales} ₽")

    kb = build_supervisor_point_shifts_menu(shifts, total_income, point_name, point_id)
    return "\n".join(lines), kb


async def handle_supervisor_users_list(event: Event) -> Tuple[str, Optional[dict]]:
    """Показывает список всех пользователей, работавших на точках супервайзера."""
    user = await get_user_by_vk_id(event.user_id)
    if not user:
        return "❌ Пользователь не найден.", None

    users = await get_users_for_supervisor(user.id)
    if not users:
        return (
            "👥 **Пользователи**\n\n"
            "📭 Нет пользователей, которые работали смены на ваших точках.",
            build_back_menu({"cmd": "supervisor_main"}).get_keyboard()
        )

    session = session_manager.get_session(event.user_id)
    session.push_menu("supervisor_users_list")

    lines = ["👥 **Пользователи на моих точках:**\n"]
    for u in users:
        lines.append(f"• **{u.username or f'ID {u.vk_id}'}**")

    kb = build_supervisor_users_list_menu(users)
    return "\n".join(lines), kb


async def handle_supervisor_user_shifts(event: Event, user_id: int) -> Tuple[str, Optional[dict]]:
    """Показывает смены конкретного пользователя на точках супервайзера + общая выручка."""
    supervisor = await get_user_by_vk_id(event.user_id)
    if not supervisor:
        return "❌ Пользователь не найден.", None

    shifts, total_revenue = await get_user_shifts_for_supervisor(user_id, supervisor.id)

    # Имя пользователя
    from ..auth import get_user_by_vk_id as get_user
    target_user = await get_user(user_id)
    username = target_user.username or f"ID {target_user.vk_id}" if target_user else f"ID {user_id}"

    if not shifts:
        return (
            f"👤 **{username}**\n\n"
            f"📭 Смены не найдены.\n"
            f"💰 Общая выручка: 0 ₽",
            build_back_menu({"cmd": "supervisor_users_list"}).get_keyboard()
        )

    session = session_manager.get_session(event.user_id)
    session.push_menu("supervisor_user_shifts")

    lines = [
        f"👤 **{username}**\n",
        f"💰 **Общая выручка:** {total_revenue:.2f} ₽\n",
        f"📅 **Смены:**\n",
    ]
    for shift in shifts:
        status_icon = "🟢" if shift.status == config.SHIFT_STATUS_OPEN else "🔴"
        date_str = shift.started_at.strftime("%d.%m.%Y %H:%M")
        sales = shift.total_sales or 0
        lines.append(f"{status_icon} #{shift.id} от {date_str} — 💰 {sales} ₽")

    kb = build_supervisor_user_shifts_menu(shifts, total_revenue, username, user_id)
    return "\n".join(lines), kb


# =====================================================================
# ХЕНДЛЕРЫ УПРАВЛЕНИЯ ПРИВЯЗКАМИ СУПЕРВАЙЗЕРОВ (АДМИН)
# =====================================================================

async def handle_admin_assign_city(event: Event) -> Tuple[str, Optional[dict]]:
    """Показывает список городов для назначения супервайзеру."""
    page = event.payload.get("page", 0)
    session = session_manager.get_session(event.user_id)
    session.push_menu("admin_assign_city")

    cities = await list_cities()
    if not cities:
        return "📭 Города не найдены.", build_back_menu({"cmd": "menu", "menu": "admin_assignments"}).get_keyboard()

    lines = ["🏙️ **Выберите город для назначения супервайзеру:**\n"]

    if len(cities) <= 5:
        for city in cities:
            lines.append(f"• {city.name}")
        kb = VKKeyboard()
        for city in cities:
            kb.add_callback_button(
                f"🏙️ {city.name}",
                {"cmd": "admin_assign_city_choose_supervisor", "city_id": city.id},
                color="primary"
            )
        kb.add_back_button({"cmd": "menu", "menu": "admin_assignments"})
        kb.add_main_menu_button()
        return "\n".join(lines), kb.get_keyboard()

    # С пагинацией
    page_label, total_pages, kb = build_paginated_keyboard(
        items=cities,
        item_to_button=lambda c: {
            "text": f"🏙️ {c.name}",
            "payload": {"cmd": "admin_assign_city_choose_supervisor", "city_id": c.id},
            "color": "primary",
        },
        base_payload={"origin_cmd": "admin_assign_city", "page": 0},
        current_page=page,
        back_payload={"cmd": "menu", "menu": "admin_assignments"},
    )
    lines.append(f" ({page + 1}/{total_pages})" if total_pages > 1 else "")
    return "\n".join(lines), kb


async def handle_admin_assign_city_choose_supervisor(event: Event, city_id: int) -> Tuple[str, Optional[dict]]:
    """Показывает список супервайзеров для назначения на город (с пагинацией)."""
    from ..services.point_service import get_city_by_id
    city = await get_city_by_id(city_id)
    city_name = city.name if city else f"ID {city_id}"

    supervisors = await get_all_supervisors()
    if not supervisors:
        return (
            f"❌ Нет супервайзеров в системе. Сначала назначьте роль 'supervisor' пользователю.",
            build_back_menu({"cmd": "admin_assign_city"}).get_keyboard()
        )

    session = session_manager.get_session(event.user_id)
    session.push_menu("admin_assign_city_choose_supervisor")

    page = event.payload.get("page", 0)
    lines = [f"🏙️ **{city_name}**\n\n👤 **Выберите супервайзера:**\n"]

    if len(supervisors) <= 5:
        for sup in supervisors:
            lines.append(f"• {sup.username or f'VK ID {sup.vk_id}'}")
        kb = VKKeyboard()
        for sup in supervisors:
            kb.add_callback_button(
                f"👤 {sup.username or f'ID {sup.vk_id}'}",
                {"cmd": "admin_assign_city_confirm", "city_id": city_id, "supervisor_id": sup.id},
                color="primary"
            )
        kb.add_back_button({"cmd": "admin_assign_city"})
        kb.add_main_menu_button()
        return "\n".join(lines), kb.get_keyboard()

    page_label, total_pages, kb = build_paginated_keyboard(
        items=supervisors,
        item_to_button=lambda sup: {
            "text": f"👤 {sup.username or f'ID {sup.vk_id}'}",
            "payload": {"cmd": "admin_assign_city_confirm", "city_id": city_id, "supervisor_id": sup.id},
            "color": "primary",
        },
        base_payload={"origin_cmd": "admin_assign_city_choose_supervisor", "city_id": city_id, "page": 0},
        current_page=page,
        back_payload={"cmd": "admin_assign_city"},
    )
    return "\n".join(lines), kb


async def handle_admin_assign_city_confirm(event: Event, city_id: int, supervisor_id: int) -> Tuple[str, Optional[dict]]:
    """Подтверждает назначение супервайзера на все точки города."""
    success, message = await assign_supervisor_to_city(supervisor_id, city_id)
    kb = VKKeyboard()
    kb.add_back_button({"cmd": "menu", "menu": "admin_assignments"})
    kb.add_main_menu_button()
    return message, kb.get_keyboard()


async def handle_admin_assign_points(event: Event) -> Tuple[str, Optional[dict]]:
    """Показывает список точек для назначения супервайзеру (с пагинацией, если >10)."""
    page = event.payload.get("page", 0)
    session = session_manager.get_session(event.user_id)
    session.push_menu("admin_assign_points")

    from ..services.point_service import get_all_points
    points = await get_all_points()
    if not points:
        return "📭 Точки не найдены.", build_back_menu({"cmd": "menu", "menu": "admin_assignments"}).get_keyboard()

    lines = ["📍 **Выберите точку для назначения супервайзеру:**\n"]

    if len(points) <= 4:
        for point in points:
            lines.append(f"• {point.name}")
        kb = VKKeyboard()
        for point in points:
            kb.add_callback_button(
                f"📍 {point.name}",
                {"cmd": "admin_assign_point_choose_supervisor", "point_id": point.id},
                color="primary"
            )
        kb.add_back_button({"cmd": "menu", "menu": "admin_assignments"})
        kb.add_main_menu_button()
        return "\n".join(lines), kb.get_keyboard()

    # С пагинацией
    page_label, total_pages, kb = build_paginated_keyboard(
        items=points,
        item_to_button=lambda p: {
            "text": f"📍 {p.name}",
            "payload": {"cmd": "admin_assign_point_choose_supervisor", "point_id": p.id},
            "color": "primary",
        },
        base_payload={"origin_cmd": "admin_assign_points", "page": 0},
        current_page=page,
        back_payload={"cmd": "menu", "menu": "admin_assignments"},
    )
    return "\n".join(lines), kb


async def handle_admin_assign_point_choose_supervisor(event: Event, point_id: int) -> Tuple[str, Optional[dict]]:
    """Показывает список супервайзеров для назначения на точку (с пагинацией)."""
    point = await get_point_by_id(point_id)
    point_name = point.name if point else f"ID {point_id}"

    supervisors = await get_all_supervisors()
    if not supervisors:
        return (
            f"❌ Нет супервайзеров в системе.",
            build_back_menu({"cmd": "admin_assign_points"}).get_keyboard()
        )

    session = session_manager.get_session(event.user_id)
    session.push_menu("admin_assign_point_choose_supervisor")

    page = event.payload.get("page", 0)
    lines = [f"📍 **{point_name}**\n\n👤 **Выберите супервайзера:**\n"]

    if len(supervisors) <= 5:
        for sup in supervisors:
            lines.append(f"• {sup.username or f'VK ID {sup.vk_id}'}")
        kb = VKKeyboard()
        for sup in supervisors:
            kb.add_callback_button(
                f"👤 {sup.username or f'ID {sup.vk_id}'}",
                {"cmd": "admin_assign_point_confirm", "point_id": point_id, "supervisor_id": sup.id},
                color="primary"
            )
        kb.add_back_button({"cmd": "admin_assign_points"})
        kb.add_main_menu_button()
        return "\n".join(lines), kb.get_keyboard()

    page_label, total_pages, kb = build_paginated_keyboard(
        items=supervisors,
        item_to_button=lambda sup: {
            "text": f"👤 {sup.username or f'ID {sup.vk_id}'}",
            "payload": {"cmd": "admin_assign_point_confirm", "point_id": point_id, "supervisor_id": sup.id},
            "color": "primary",
        },
        base_payload={"origin_cmd": "admin_assign_point_choose_supervisor", "point_id": point_id, "page": 0},
        current_page=page,
        back_payload={"cmd": "admin_assign_points"},
    )
    return "\n".join(lines), kb


async def handle_admin_assign_point_confirm(event: Event, point_id: int, supervisor_id: int) -> Tuple[str, Optional[dict]]:
    """Подтверждает назначение супервайзера на точку."""
    success, message = await assign_supervisor_to_point(supervisor_id, point_id)
    kb = VKKeyboard()
    kb.add_back_button({"cmd": "menu", "menu": "admin_assignments"})
    kb.add_main_menu_button()
    return message, kb.get_keyboard()


async def handle_admin_view_assignments(event: Event) -> Tuple[str, Optional[dict]]:
    """Показывает все привязки супервайзеров (с пагинацией)."""
    from ..models.city import City
    from ..services.point_service import get_all_assignments_grouped

    page = event.payload.get("page", 0)

    all_assignments = await get_all_assignments_grouped()
    if not all_assignments:
        return (
            "📭 Нет привязок супервайзеров.",
            build_back_menu({"cmd": "menu", "menu": "admin_assignments"}).get_keyboard()
        )

    # Строим плоский список кнопок удаления для каждой привязки
    assignment_buttons = []  # {"text": ..., "payload": ...}
    lines = ["📋 **Текущие привязки супервайзеров:**\n"]

    for sup, points in all_assignments:
        sup_name = sup.username or f"VK ID {sup.vk_id}"
        if not points:
            lines.append(f"👤 **{sup_name}** (ID: {sup.id}): 📭 нет привязок\n")
        else:
            # Группируем точки по городам
            city_groups: dict = {}
            for point, city in points:
                if city.id not in city_groups:
                    city_groups[city.id] = {"city": city, "points": []}
                city_groups[city.id]["points"].append(point)

            for cid, group in city_groups.items():
                city_name = group["city"].name
                pts = group["points"]
                for p in pts:
                    assignment_buttons.append({
                        "text": f"❌ {sup_name} → {city_name}: {p.name}",
                        "payload": {"cmd": "admin_remove_assignment", "supervisor_id": sup.id, "point_id": p.id},
                        "color": "negative",
                    })
                # Кнопка удалить все точки города (если >1)
                if len(pts) > 1:
                    assignment_buttons.append({
                        "text": f"🗑️ {sup_name} → весь {city_name}",
                        "payload": {"cmd": "admin_remove_city_assignments", "supervisor_id": sup.id, "city_id": cid},
                        "color": "negative",
                    })

    total_count = len(assignment_buttons)

    if total_count == 0:
        return (
            "📭 Нет привязок супервайзеров.",
            build_back_menu({"cmd": "menu", "menu": "admin_assignments"}).get_keyboard()
        )

    if total_count <= 3:
        lines.append(f"Всего привязок: {total_count}\n")
        kb = VKKeyboard()
        for btn in assignment_buttons:
            lines.append(f"• {btn['text']}")
            kb.add_callback_button(btn["text"], btn["payload"], btn["color"])
        kb.add_back_button({"cmd": "menu", "menu": "admin_assignments"})
        kb.add_main_menu_button()
        return "\n".join(lines), kb.get_keyboard()

    # С пагинацией
    page_label, total_pages, kb = build_paginated_keyboard(
        items=assignment_buttons,
        item_to_button=lambda btn: {
            "text": btn["text"],
            "payload": btn["payload"],
            "color": btn["color"],
        },
        base_payload={"origin_cmd": "admin_view_assignments", "page": 0},
        current_page=page,
        back_payload={"cmd": "menu", "menu": "admin_assignments"},
        main_menu=False,
    )
    lines.append(f"Всего привязок: {total_count}{page_label}\n")
    return "\n".join(lines), kb


async def handle_admin_remove_assignment(event: Event, supervisor_id: int, point_id: int) -> Tuple[str, Optional[dict]]:
    """Удаляет привязку супервайзера к точке."""
    success, message = await remove_supervisor_from_point(supervisor_id, point_id)
    kb = VKKeyboard()
    kb.add_back_button({"cmd": "admin_view_assignments"})
    kb.add_main_menu_button()
    return message, kb.get_keyboard()


async def handle_admin_remove_city_assignments(event: Event, supervisor_id: int, city_id: int) -> Tuple[str, Optional[dict]]:
    """Удаляет все привязки супервайзера к точкам города."""
    success, message = await remove_supervisor_from_city(supervisor_id, city_id)
    kb = VKKeyboard()
    kb.add_back_button({"cmd": "admin_view_assignments"})
    kb.add_main_menu_button()
    return message, kb.get_keyboard()


# =====================================================================
# ДИСПЕТЧЕР НАВИГАЦИИ (MAP команд -> хендлеров)
# =====================================================================

# Словарь маршрутизации: {callback_cmd: handler_function}
NAV_HANDLERS = {
    "main_menu": handle_main_menu,
    "back": None,  # обрабатывается отдельно
    # Админ
    "admin_users": handle_admin_users_menu,
    "admin_points": handle_admin_points_menu,
    "admin_assignments": handle_admin_assignments_menu,
    "admin_reports": handle_admin_reports_menu,
    # Супервайзер
    "supervisor_cities": handle_supervisor_cities,
    "supervisor_points": None,  # с city_id
    "supervisor_reports": handle_supervisor_reports,
    "supervisor_main": handle_supervisor_main_menu,
    "supervisor_points_list": handle_supervisor_points_list,
    "supervisor_users_list": handle_supervisor_users_list,
    # Точка
    "point_actions": None,  # с point_id
    "point_shifts": None,  # с point_id
    "shift_detail": None,  # с shift_id
    # Продавец
    "seller_open_shift": handle_seller_open_shift,
    "seller_close_shift": handle_seller_close_shift,
    "seller_my_shift": handle_seller_my_shift,
    # Подтверждения
    "confirm": None,  # обрабатывается отдельно
    "cancel": None,  # обрабатывается отдельно
}


# =====================================================================
# ХЕНДЛЕРЫ НАЗНАЧЕНИЯ РОЛИ (АДМИН)
# =====================================================================

async def handle_admin_set_role_users(event: Event) -> Tuple[str, Optional[dict]]:
    """Список пользователей для назначения роли (админ)."""
    from ..services.point_service import get_all_users

    users = await get_all_users()
    if not users:
        return "📭 Пользователи не найдены.", build_back_menu({"cmd": "menu", "menu": "admin_users"}).get_keyboard()

    role_labels = {
        config.ROLE_ADMIN: "👑",
        config.ROLE_SUPERVISOR: "🔍",
        config.ROLE_SELLER: "🛒",
    }

    page = event.payload.get("page", 0)

    def user_to_button(user) -> Dict[str, Any]:
        icon = role_labels.get(user.role, "❓")
        return {
            "text": f"{icon} {user.username}",
            "payload": {"cmd": "admin_set_role_choose_role", "user_id": user.id, "vk_id": user.vk_id},
            "color": "primary",
        }

    page_label, total_pages, kb = build_paginated_keyboard(
        items=users,
        item_to_button=user_to_button,
        base_payload={"origin_cmd": "admin_set_role_choose_user", "page": 0},
        current_page=page,
        back_payload={"cmd": "menu", "menu": "admin_users"},
    )

    lines = [f"🔄 **Выберите пользователя для смены роли:**{page_label}\n"]
    start_idx = page * ITEMS_PER_PAGE
    end_idx = start_idx + ITEMS_PER_PAGE
    page_users = users[start_idx:end_idx]

    for user in page_users:
        icon = role_labels.get(user.role, "❓")
        lines.append(f"{icon} **{user.username}** (VK ID: {user.vk_id})")

    return "\n".join(lines), kb


async def handle_admin_set_role_choose_role(event: Event, user_id: int, vk_id: str) -> Tuple[str, Optional[dict]]:
    """Меню выбора новой роли для пользователя (админ)."""
    from ..auth import get_user_by_vk_id as get_user

    user = await get_user(vk_id)
    if not user:
        return "❌ Пользователь не найден.", None

    current_role_label = _get_role_label(user.role)

    kb = VKKeyboard()
    kb.add_callback_button("👑 Администратор", {"cmd": "admin_set_role_confirm", "user_id": user_id, "vk_id": vk_id, "role": config.ROLE_ADMIN}, color="primary")
    kb.add_callback_button("🔍 Супервайзер", {"cmd": "admin_set_role_confirm", "user_id": user_id, "vk_id": vk_id, "role": config.ROLE_SUPERVISOR}, color="primary")
    kb.add_callback_button("🛒 Продавец", {"cmd": "admin_set_role_confirm", "user_id": user_id, "vk_id": vk_id, "role": config.ROLE_SELLER}, color="primary")
    kb.add_back_button({"cmd": "admin_set_role"})

    return (
        f"👤 **{user.username}**\n"
        f"Текущая роль: {current_role_label}\n\n"
        f"Выберите новую роль:",
        kb.get_keyboard()
    )


async def handle_admin_set_role_confirm(event: Event, user_id: int, vk_id: str, role: str) -> Tuple[str, Optional[dict]]:
    """Подтверждение смены роли (админ)."""
    from ..auth import get_user_by_vk_id as get_user

    user = await get_user(vk_id)
    if not user:
        return "❌ Пользователь не найден.", None

    username = user.username
    current_role_label = _get_role_label(user.role)
    new_role_label = _get_role_label(role)

    kb = VKKeyboard()
    kb.add_confirm_buttons("set_role", {"user_id": user_id, "vk_id": vk_id, "role": role})
    kb.add_back_button({"cmd": "admin_set_role_choose_role", "user_id": user_id, "vk_id": vk_id})

    return (
        f"⚠️ **Подтвердите смену роли**\n\n"
        f"👤 Пользователь: {username}\n"
        f"📋 Текущая роль: {current_role_label}\n"
        f"📋 Новая роль: {new_role_label}\n\n"
        f"Вы уверены, что хотите сменить роль?",
        kb.get_keyboard()
    )


async def route_callback(event: Event) -> Optional[Tuple[str, Optional[dict]]]:
    """
    Маршрутизирует callback-событие к соответствующему хендлеру.
    Включает RBAC-проверку через Redis-кэш ролей.
    """
    cmd = event.payload.get("cmd", "")
    menu = event.payload.get("menu", "")
    logger.info("Routing callback: cmd=%s, menu=%s, payload=%s", cmd, menu, event.payload)

    # 0. RBAC-проверка через Redis-кэш
    # Определяем команду для проверки: если cmd="menu", проверяем menu; иначе проверяем cmd
    check_cmd = menu if cmd == "menu" else cmd
    
    if check_cmd and check_cmd not in COMMON_COMMANDS:
        from ..redis_client import get_cached_role, set_cached_role
        
        vk_id_str = str(event.user_id)
        role = await get_cached_role(vk_id_str)
        
        if not role:
            # Нет в кэше — запрос к БД + запись в Redis
            user = await get_user_by_vk_id(event.user_id)
            if not user or not user.is_active:
                return (
                    "❌ **Нет доступа**\n\n"
                    "Вы не зарегистрированы или не активированы.\n"
                    "Нажмите «🏠 Главное меню».",
                    None
                )
            role = user.role
            await set_cached_role(vk_id_str, role)
        
        # Проверка: есть ли команда в разрешённых для роли
        allowed = ROLE_COMMANDS.get(role, set()) | COMMON_COMMANDS
        if check_cmd not in allowed:
            role_label = _get_role_label(role)
            return (
                f"❌ **Нет доступа к этой функции**\n\n"
                f"Ваша роль: {role_label}\n"
                f"Возможно, ваша роль была изменена.\n"
                f"Нажмите «🏠 Главное меню» для актуального меню.",
                None
            )

    # 1. Обработка меню
    if cmd == "menu":
        if menu == "main":
            return await handle_main_menu(event)
        elif menu == "admin_users":
            return await handle_admin_users_menu(event)
        elif menu == "admin_points":
            return await handle_admin_points_menu(event)
        elif menu == "admin_assignments":
            return await handle_admin_assignments_menu(event)
        elif menu == "admin_reports":
            return await handle_admin_reports_menu(event)
        elif menu == "supervisor_cities":
            return await handle_supervisor_cities(event)
        elif menu == "supervisor_points":
            city_id = event.payload.get("city_id")
            if city_id:
                return await handle_supervisor_points(event, city_id)
        elif menu == "point_actions":
            point_id = event.payload.get("point_id")
            if point_id:
                return await handle_point_actions(event, point_id)
        elif menu == "supervisor_reports":
            return await handle_supervisor_reports(event)

    # 2. Специфические команды
    elif cmd == "main_menu":
        return await handle_main_menu(event)

    elif cmd == "admin_list_users":
        return await handle_report_users(event)
    elif cmd == "admin_list_points":
        from ..services.point_service import get_all_points
        points = await get_all_points()
        if not points:
            text = "📭 Точки не найдены."
        else:
            lines = ["📍 **Все торговые точки:**\n"]
            for point in points:
                lines.append(f"• {point.name}")
            text = "\n".join(lines)
        kb = VKKeyboard()
        kb.add_back_button({"cmd": "menu", "menu": "admin_points"})
        kb.add_main_menu_button()
        return text, kb.get_keyboard()
    elif cmd == "admin_cities":
        cities = await list_cities()
        if not cities:
            text = "📭 Города не найдены."
        else:
            lines = ["🏙️ **Список городов:**\n"]
            for city in cities:
                lines.append(f"• {city.name}")
            text = "\n".join(lines)
        kb = VKKeyboard()
        kb.add_back_button({"cmd": "menu", "menu": "admin_points"})
        kb.add_main_menu_button()
        return text, kb.get_keyboard()

    elif cmd == "admin_set_role":
        return await handle_admin_set_role_users(event)
    elif cmd == "admin_set_role_choose_user":
        return await handle_admin_set_role_users(event)
    elif cmd == "admin_set_role_choose_role":
        user_id = event.payload.get("user_id")
        vk_id = event.payload.get("vk_id")
        if user_id and vk_id:
            return await handle_admin_set_role_choose_role(event, user_id, vk_id)
    elif cmd == "admin_set_role_confirm":
        user_id = event.payload.get("user_id")
        vk_id = event.payload.get("vk_id")
        role = event.payload.get("role")
        if user_id and vk_id and role:
            return await handle_admin_set_role_confirm(event, user_id, vk_id, role)

    elif cmd == "admin_assign_city":
        return await handle_admin_assign_city(event)
    elif cmd == "admin_assign_city_choose_supervisor":
        city_id = event.payload.get("city_id")
        if city_id:
            return await handle_admin_assign_city_choose_supervisor(event, city_id)
    elif cmd == "admin_assign_city_confirm":
        city_id = event.payload.get("city_id")
        supervisor_id = event.payload.get("supervisor_id")
        if city_id and supervisor_id:
            return await handle_admin_assign_city_confirm(event, city_id, supervisor_id)

    elif cmd == "admin_assign_points":
        return await handle_admin_assign_points(event)
    elif cmd == "admin_assign_point_choose_supervisor":
        point_id = event.payload.get("point_id")
        if point_id:
            return await handle_admin_assign_point_choose_supervisor(event, point_id)
    elif cmd == "admin_assign_point_confirm":
        point_id = event.payload.get("point_id")
        supervisor_id = event.payload.get("supervisor_id")
        if point_id and supervisor_id:
            return await handle_admin_assign_point_confirm(event, point_id, supervisor_id)

    elif cmd == "admin_view_assignments":
        return await handle_admin_view_assignments(event)
    elif cmd == "admin_remove_assignment":
        supervisor_id = event.payload.get("supervisor_id")
        point_id = event.payload.get("point_id")
        if supervisor_id and point_id:
            return await handle_admin_remove_assignment(event, supervisor_id, point_id)
    elif cmd == "admin_remove_city_assignments":
        supervisor_id = event.payload.get("supervisor_id")
        city_id = event.payload.get("city_id")
        if supervisor_id and city_id:
            return await handle_admin_remove_city_assignments(event, supervisor_id, city_id)

    elif cmd == "admin_add_point":
        return (
            "🛠️ **Добавление точки**\n\nФункция в разработке.",
            build_back_menu({"cmd": "menu", "menu": "admin_points"}).get_keyboard()
        )

    elif cmd == "admin_add_user":
        session_manager.set_awaiting_text(event.user_id, "admin_add_user_vk_id")
        session = session_manager.get_session(event.user_id)
        session.pending_add_user_data = {"is_admin": True}
        kb = VKKeyboard()
        kb.add_back_button({"cmd": "menu", "menu": "admin_users"})
        return (
            "👤 **Добавление пользователя**\n\n"
            "Введите VK ID нового пользователя:",
            kb.get_keyboard()
        )

    elif cmd == "admin_add_user_choose_role":
        vk_id = event.payload.get("vk_id")
        if not vk_id:
            return "❌ Ошибка: VK ID не указан.", None
        session = session_manager.get_session(event.user_id)
        session.pending_add_user_data["vk_id"] = vk_id
        kb = VKKeyboard()
        kb.add_callback_button("👑 Администратор", {"cmd": "admin_add_user_create", "role": config.ROLE_ADMIN}, color="primary")
        kb.add_callback_button("🔍 Супервайзер", {"cmd": "admin_add_user_create", "role": config.ROLE_SUPERVISOR}, color="primary")
        kb.add_callback_button("🛒 Продавец", {"cmd": "admin_add_user_create", "role": config.ROLE_SELLER}, color="primary")
        kb.add_back_button({"cmd": "menu", "menu": "admin_users"})
        return (
            f"👤 **Добавление пользователя (VK ID: {vk_id})**\n\nВыберите роль:",
            kb.get_keyboard()
        )

    elif cmd == "admin_add_user_create":
        role = event.payload.get("role")
        session = session_manager.get_session(event.user_id)
        vk_id = session.pending_add_user_data.get("vk_id")
        if not vk_id or not role:
            return "❌ Ошибка: не хватает данных.", None
        from ..auth import create_pending_user
        success, message, user = await create_pending_user(
            vk_id=vk_id,
            role=role,
            username=f"user_{vk_id}",
        )
        session.pending_add_user_data = {}
        session.push_menu("admin_users")
        kb = build_admin_users_menu()
        kb.add_back_button({"cmd": "menu", "menu": "admin_users"})
        if success:
            return (
                f"✅ Пользователь добавлен!\n\nVK ID: {vk_id}\nРоль: {role}\n"
                f"Статус: ⏳ Ожидает заявку\n\n"
                f"Пользователь должен подать заявку — бот автоматически её одобрит.",
                kb.get_keyboard()
            )
        return message, kb.get_keyboard()

    elif cmd == "apply_shift":
        # Подача заявки пользователем (активация аккаунта)
        from ..rate_limiter import rate_limiter
        from ..auth import activate_user

        # Проверка лимита подачи заявок (DDoS защита)
        if not rate_limiter.check_apply_limit(event.user_id):
            remaining = rate_limiter.get_ban_remaining(event.user_id)
            if remaining > 0:
                return (
                    f"⚠️ Слишком много попыток. Вы заблокированы на {remaining} сек.",
                    None
                )
            return (
                f"⚠️ Слишком много попыток подачи заявки. Подождите {config.RATE_LIMIT_APPLY_WINDOW} сек.",
                None
            )

        # Проверяем наличие пользователя с is_active=False и активируем
        success, message = await activate_user(event.user_id)
        if success:
            # Возвращаем главное меню с новой активной ролью
            return await handle_main_menu(event)
        return message, None

    elif cmd == "supervisor_add_seller":
        session_manager.set_awaiting_text(event.user_id, "supervisor_add_seller_vk_id")
        session = session_manager.get_session(event.user_id)
        session.pending_add_user_data = {"is_admin": False}
        kb = VKKeyboard()
        kb.add_back_button({"cmd": "supervisor_main"})
        return (
            "👤 **Добавление продавца**\n\n"
            "Введите VK ID нового продавца:",
            kb.get_keyboard()
        )

    elif cmd == "end_chat":
        session_manager.end_chat(event.user_id)
        kb = build_seller_main_menu(False)
        return (
            "✅ Чат завершён.",
            kb.get_keyboard()
        )

    elif cmd in ("seller_contact", "contact_seller"):
        user = await get_user_by_vk_id(event.user_id)
        if not user:
            return "❌ Пользователь не найден.", None

        from ..services.point_service import get_user_point
        from ..models.supervisor_assignment import SupervisorAssignment
        from ..models.point import Point
        from ..models.user import User
        from ..database import async_session_factory
        from sqlalchemy import select

        point = await get_user_point(user.id)
        supervisor = None

        if point:
            # Если есть точка - ищем супервайзера по городу точки
            city_id = point.city_id
            async with async_session_factory() as session:
                r = await session.execute(
                    select(SupervisorAssignment.supervisor_id)
                    .join(Point, Point.id == SupervisorAssignment.point_id)
                    .where(Point.city_id == city_id)
                    .limit(1)
                )
                supervisor_id = r.scalar_one_or_none()

                if supervisor_id:
                    r2 = await session.execute(
                        select(User).where(User.id == supervisor_id)
                    )
                    supervisor = r2.scalar_one_or_none()

        if not supervisor:
            # Если точки нет или по городу не найден - берём любого супервайзера
            async with async_session_factory() as session:
                r = await session.execute(
                    select(User)
                    .where(User.role == config.ROLE_SUPERVISOR)
                    .limit(1)
                )
                supervisor = r.scalar_one_or_none()

        if not supervisor:
            return (
                "❌ Не удалось найти супервайзера.\nОбратитесь к администратору.",
                (await handle_main_menu(event))[1],
            )

        # Запускаем режим чата
        session_manager.start_chat(event.user_id, supervisor.vk_id)

        text = (
            f"👔 **Режим чата с супервайзером: {supervisor.username}**\n\n"
            f"Теперь все ваши сообщения будут отправляться супервайзеру.\n"
            f"Для завершения чата нажмите кнопку ниже."
        )
        kb = VKKeyboard()
        kb.add_callback_button("❌ Завершить чат", {"cmd": "end_chat"}, color="negative")
        kb.add_back_button({"cmd": "back"})

        return text, kb.get_keyboard()

    elif cmd == "point_shifts":
        point_id = event.payload.get("point_id")
        if point_id:
            return await handle_point_shifts(event, point_id)

    elif cmd == "shift_detail":
        shift_id = event.payload.get("shift_id")
        if shift_id:
            return await handle_shift_detail(event, shift_id)

    elif cmd == "seller_open_shift":
        return await handle_seller_open_shift(event)

    elif cmd == "seller_close_shift":
        return await handle_seller_close_shift(event)

    elif cmd == "seller_my_shift":
        return await handle_seller_my_shift(event)

    # 3. Отчёты
    elif cmd == "report_points":
        return await handle_report_points(event)
    elif cmd == "report_users":
        return await handle_report_users(event)
    elif cmd == "report_shifts":
        return await handle_report_shifts(event)
    elif cmd == "report_collect":
        return await handle_report_collect(event)
    elif cmd == "point_detail":
        point_id = event.payload.get("point_id")
        if point_id:
            return await handle_point_detail(event, point_id)
    elif cmd == "user_detail":
        user_id = event.payload.get("user_id")
        if user_id:
            return await handle_user_detail(event, user_id)

    elif cmd == "admin_delete_user":
        user_id = event.payload.get("user_id")
        vk_id = event.payload.get("vk_id")
        if user_id and vk_id:
            # Показываем подтверждение удаления
            kb = VKKeyboard()
            kb.add_confirm_buttons("delete_user", {"user_id": user_id, "vk_id": vk_id})
            kb.add_back_button({"cmd": "user_detail", "user_id": user_id})
            return (
                f"⚠️ **Подтвердите удаление**\n\n"
                f"Пользователь VK ID: {vk_id}\n"
                f"Будет полностью удалён из системы.\n\n"
                f"Вы уверены?",
                kb.get_keyboard()
            )

    elif cmd == "admin_delete_user_confirm":
        # Обрабатываем через confirm с action=delete_user
        pass

    # 4. Новые команды супервайзера
    elif cmd == "supervisor_main":
        return await handle_supervisor_main_menu(event)
    elif cmd == "supervisor_points_list":
        return await handle_supervisor_points_list(event)
    elif cmd == "supervisor_point_shifts":
        point_id = event.payload.get("point_id")
        if point_id:
            return await handle_supervisor_point_shifts(event, point_id)
    elif cmd == "supervisor_users_list":
        return await handle_supervisor_users_list(event)
    elif cmd == "supervisor_user_shifts":
        user_id = event.payload.get("user_id")
        if user_id:
            return await handle_supervisor_user_shifts(event, user_id)

    # 5. Подтверждения
    elif cmd == "confirm":
        action = event.payload.get("action")
        session = session_manager.get_session(event.user_id)

        if action == "open_shift":
            return await handle_confirm_open_shift(event)
        elif action == "close_shift":
            return await handle_confirm_close_shift(event)
        elif action == "delete_user":
            vk_id = event.payload.get("vk_id")
            if vk_id:
                from ..auth import delete_user
                success, message = await delete_user(vk_id)
                # Redis обновится автоматически через триггер LISTEN/NOTIFY
                kb = VKKeyboard()
                kb.add_back_button({"cmd": "menu", "menu": "admin_users"})
                kb.add_main_menu_button()
                return message, kb.get_keyboard()
        elif action == "set_role":
            vk_id = event.payload.get("vk_id")
            role = event.payload.get("role")
            if vk_id and role:
                from ..auth import set_user_role
                success = await set_user_role(vk_id, role)
                # Redis обновится автоматически через триггер LISTEN/NOTIFY
                kb = VKKeyboard()
                kb.add_callback_button("📋 Меню", {"cmd": "menu", "menu": "admin_users"}, color="primary")
                if success:
                    role_label = _get_role_label(role)
                    return (
                        f"✅ **Роль успешно сменена!**\n\n"
                        f"Новая роль: {role_label}",
                        kb.get_keyboard()
                    )
                return "❌ Ошибка при смене роли.", kb.get_keyboard()

    elif cmd == "cancel":
        session = session_manager.get_session(event.user_id)
        session.clear_pending()
        session.clear_navigation()
        return (
            "✅ Действие отменено.",
            (await handle_main_menu(event))[1]
        )

    # 6. Пагинация — перенаправляем на тот же handler с page из payload
    elif cmd == "paginate":
        page = event.payload.get("page", 0)
        origin_cmd = event.payload.get("origin_cmd", "")
        # Определяем, какой handler вызвать, и передаём page через payload
        new_payload = {**event.payload, "cmd": origin_cmd}
        event.payload = new_payload
        # Пробуем маршрутизировать как исходную команду
        result = await route_callback(event)
        if result is not None:
            return result
        return None

    # 7. Назад
    elif cmd == "back":
        session = session_manager.get_session(event.user_id)
        session.pop_menu()
        # Возвращаемся в предыдущее меню
        return await handle_back(event)

    logger.warning("Unknown callback command: %s", cmd)
    return None


async def handle_back(event: Event) -> Tuple[str, Optional[dict]]:
    """
    Обрабатывает кнопку «Назад» — возврат в предыдущее меню.
    Работает на основе стека навигации.
    """
    session = session_manager.get_session(event.user_id)
    session.pop_menu()
    session_manager.set_awaiting_text(event.user_id, None)
    current = session.current_menu()

    # После pop() определяем, куда вернуться
    if current == "admin_users":
        return await handle_admin_users_menu(event)
    elif current == "admin_points":
        return await handle_admin_points_menu(event)
    elif current == "admin_assignments":
        return await handle_admin_assignments_menu(event)
    elif current == "admin_reports":
        return await handle_admin_reports_menu(event)
    elif current == "supervisor_cities":
        return await handle_supervisor_cities(event)
    elif current == "supervisor_points":
        city_id = session.selected_city_id
        if city_id:
            from ..services.point_service import get_supervisor_points
            city_points = await get_supervisor_points(event.user_id)
            if city_points:
                kb = build_supervisor_points_menu(city_points, city_id)
                return (
                    f"📍 **Точки:**\nВыберите точку:",
                    kb.get_keyboard()
                )
        return await handle_main_menu(event)
    elif current == "point_actions":
        from ..services.point_service import get_supervisor_points
        city_points = await get_supervisor_points(event.user_id)
        if city_points:
            city_id = session.selected_city_id or city_points[0][0].id
            kb = build_supervisor_points_menu(city_points, city_id)
            return (
                f"📍 **Точки:**\nВыберите точку:",
                kb.get_keyboard()
            )
        return await handle_main_menu(event)
    elif current == "supervisor_main":
        return await handle_supervisor_main_menu(event)
    elif current == "supervisor_points_list":
        return await handle_supervisor_points_list(event)
    elif current == "supervisor_users_list":
        return await handle_supervisor_users_list(event)

    # По умолчанию — главное меню
    return await handle_main_menu(event)