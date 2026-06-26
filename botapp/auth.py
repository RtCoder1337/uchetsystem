"""
Аутентификация и авторизация (RBAC) для VK бота.
Определяет роль пользователя по его VK ID и проверяет права доступа.
"""
import logging
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from botapp.config import config
from botapp.database import async_session_factory
from botapp.models.user import User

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