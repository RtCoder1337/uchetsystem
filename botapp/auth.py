"""
Аутентификация и авторизация (RBAC) для VK бота.
Определяет роль пользователя по его VK ID и проверяет права доступа.
"""
import logging
from typing import List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import config
from .database import async_session_factory
from .models.user import User
from .models.user_assignment import UserAssignment

logger = logging.getLogger(__name__)


class RBAC:
    """
    Управление доступом на основе ролей (RBAC).
    Реализует проверку прав для каждой роли.
    """

    # Права для каждой роли
    PERMISSIONS = {
        config.ROLE_ADMIN: {
            "manage_users": True,
            "manage_points": True,
            "manage_cities": True,
            "assign_supervisors": True,
            "view_all_shifts": True,
            "manage_own_shift": False,  # Админ не управляет сменами
        },
        config.ROLE_SUPERVISOR: {
            "manage_users": False,
            "manage_points": False,
            "manage_cities": False,
            "assign_supervisors": False,
            "view_all_shifts": False,
            "view_own_points_shifts": True,
            "manage_own_shift": False,
        },
        config.ROLE_SELLER: {
            "manage_users": False,
            "manage_points": False,
            "manage_cities": False,
            "assign_supervisors": False,
            "view_all_shifts": False,
            "view_own_points_shifts": False,
            "manage_own_shift": True,
        },
    }

    @classmethod
    def has_permission(cls, role: str, permission: str) -> bool:
        """Проверяет, есть ли у роли указанное право."""
        return cls.PERMISSIONS.get(role, {}).get(permission, False)

    @classmethod
    def get_role_label(cls, role: str) -> str:
        """Возвращает читаемое название роли."""
        labels = {
            config.ROLE_ADMIN: "👑 Администратор",
            config.ROLE_SUPERVISOR: "🔍 Супервайзер",
            config.ROLE_SELLER: "🛒 Продавец",
        }
        return labels.get(role, role)


async def get_or_create_user(
    vk_id: int,
    username: Optional[str] = None,
    role: str = config.ROLE_SELLER,
) -> User:
    """
    Получает пользователя по VK ID или создаёт нового.
    Используется при первом обращении пользователя к боту.
    """
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(User.vk_id == vk_id)
        )
        user = result.scalar_one_or_none()

        if user is None:
            user = User(
                vk_id=vk_id,
                username=username or f"user_{vk_id}",
                role=role,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            logger.info("Created new user: vk_id=%d, role=%s", vk_id, role)

        return user


async def get_user_by_vk_id(vk_id: int) -> Optional[User]:
    """Находит пользователя по VK ID."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(User.vk_id == vk_id)
        )
        return result.scalar_one_or_none()


async def set_user_role(vk_id: int, new_role: str) -> bool:
    """Изменяет роль пользователя (только для администратора)."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(User.vk_id == vk_id)
        )
        user = result.scalar_one_or_none()
        if user is None:
            return False

        user.role = new_role
        await session.commit()
        logger.info("User vk_id=%d role changed to %s", vk_id, new_role)
        return True


def is_admin(vk_id: int) -> bool:
    """Проверяет, является ли пользователь администратором."""
    return vk_id in config.ALLOWED_ADMINS


async def check_user_role(vk_id: int) -> Optional[str]:
    """Возвращает роль пользователя или None, если пользователь не найден."""
    user = await get_user_by_vk_id(vk_id)
    return user.role if user else None


async def get_user_points(user_id: int) -> List[int]:
    """Возвращает список point_id, назначенных пользователю."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(UserAssignment.point_id).where(UserAssignment.user_id == user_id)
        )
        return [row[0] for row in result.all()]


async def assign_user_to_point(user_id: int, point_id: int) -> Tuple[bool, str]:
    """Назначает пользователя на точку (создаёт запись в user_assignments)."""
    async with async_session_factory() as session:
        # Проверка дубликата
        result = await session.execute(
            select(UserAssignment).where(
                UserAssignment.user_id == user_id,
                UserAssignment.point_id == point_id,
            )
        )
        if result.scalar_one_or_none():
            return False, "❌ Пользователь уже назначен на эту точку."
        assignment = UserAssignment(user_id=user_id, point_id=point_id)
        session.add(assignment)
        await session.commit()
        return True, f"✅ Пользователь (ID: {user_id}) назначен на точку (ID: {point_id})."
