"""
Аутентификация и авторизация (RBAC) для VK бота.
Определяет роль пользователя по его VK ID и проверяет права доступа.
"""
import logging
from typing import List, Optional, Tuple, Union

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
    vk_id: Union[int, str],
    username: Optional[str] = None,
    role: str = config.ROLE_SELLER,
    is_active: bool = True,
) -> User:
    """
    Получает пользователя по VK ID или создаёт нового.
    Используется при первом обращении пользователя к боту.
    VK ID может быть числом или строкой (короткая ссылка).
    """
    vk_id_str = str(vk_id)
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(User.vk_id == vk_id_str)
        )
        user = result.scalar_one_or_none()

        if user is None:
            user = User(
                vk_id=vk_id_str,
                username=username or f"user_{vk_id_str}",
                role=role,
                is_active=is_active,
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
            logger.info("Created new user: vk_id=%s, role=%s, is_active=%s", vk_id_str, role, is_active)

        return user


async def create_pending_user(
    vk_id: Union[int, str],
    role: str = config.ROLE_SELLER,
    username: Optional[str] = None,
) -> Tuple[bool, str, Optional[User]]:
    """
    Создаёт пользователя со статусом is_active=False (ожидает заявку).
    Используется супервайзером/админом для добавления нового продавца.
    VK ID может быть числом или строкой (короткая ссылка).

    Возвращает (успех, сообщение, пользователь).
    """
    vk_id_str = str(vk_id)
    async with async_session_factory() as session:
        # Проверяем, не существует ли уже пользователь
        result = await session.execute(
            select(User).where(User.vk_id == vk_id_str)
        )
        existing = result.scalar_one_or_none()

        if existing is not None:
            if existing.is_active:
                return False, f"❌ Пользователь с VK ID {vk_id_str} уже активен.", existing
            return False, f"❌ Пользователь с VK ID {vk_id_str} уже зарегистрирован (ожидает заявку).", existing

        user = User(
            vk_id=vk_id_str,
            username=username or f"user_{vk_id_str}",
            role=role,
            is_active=False,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        logger.info("Created pending user: vk_id=%s, role=%s", vk_id_str, role)
        
        # Кэшируем роль в Redis
        from .redis_client import set_cached_role
        await set_cached_role(vk_id_str, role)
        
        return True, f"✅ Пользователь (VK ID: {vk_id_str}) добавлен. Ожидает подачу заявки.", user


async def get_pending_user(vk_id: Union[int, str]) -> Optional[User]:
    """
    Возвращает пользователя со статусом is_active=False по VK ID.
    Используется для проверки при подаче заявки.
    VK ID может быть числом или строкой (короткая ссылка).
    """
    vk_id_str = str(vk_id)
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(
                User.vk_id == vk_id_str,
                User.is_active == False,
            )
        )
        return result.scalar_one_or_none()


async def activate_user(vk_id: Union[int, str]) -> Tuple[bool, str]:
    """
    Активирует пользователя: ищет User с is_active=False и меняет на is_active=True.
    Возвращает (успех, сообщение).
    VK ID может быть числом или строкой (короткая ссылка).

    Используется при подаче заявки пользователем.
    """
    vk_id_str = str(vk_id)
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(
                User.vk_id == vk_id_str,
                User.is_active == False,
            )
        )
        user = result.scalar_one_or_none()

        if user is None:
            return False, f"❌ Заявка не найдена. Обратитесь к супервайзеру для регистрации."

        user.is_active = True
        await session.commit()
        logger.info("User activated: vk_id=%s, role=%s", vk_id_str, user.role)
        
        # Кэшируем роль в Redis
        from .redis_client import set_cached_role
        await set_cached_role(vk_id_str, user.role)
        
        return True, f"✅ Заявка одобрена! Добро пожаловать."


async def get_user_by_vk_id(vk_id: Union[int, str]) -> Optional[User]:
    """Находит пользователя по VK ID. VK ID может быть числом или строкой (короткая ссылка)."""
    vk_id_str = str(vk_id)
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(User.vk_id == vk_id_str)
        )
        return result.scalar_one_or_none()


async def set_user_role(vk_id: Union[int, str], new_role: str) -> bool:
    """Изменяет роль пользователя (только для администратора). VK ID может быть числом или строкой."""
    vk_id_str = str(vk_id)
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(User.vk_id == vk_id_str)
        )
        user = result.scalar_one_or_none()
        if user is None:
            return False

        user.role = new_role
        await session.commit()
        logger.info("User vk_id=%s role changed to %s", vk_id_str, new_role)
        
        # Обновляем кэш роли в Redis (перезапись)
        from .redis_client import update_cached_role
        await update_cached_role(vk_id_str, new_role)
        
        return True


def is_admin(vk_id: Union[int, str]) -> bool:
    """Проверяет, является ли пользователь администратором. VK ID может быть числом или строкой."""
    return str(vk_id) in config.ALLOWED_ADMINS


async def check_user_role(vk_id: Union[int, str]) -> Optional[str]:
    """Возвращает роль пользователя или None, если пользователь не найден."""
    user = await get_user_by_vk_id(vk_id)
    return user.role if user else None


async def preload_all_roles_to_redis() -> int:
    """
    Загружает роли всех существующих пользователей из БД в Redis.
    Вызывается при старте бота для инициализации кэша.
    Возвращает количество загруженных записей.
    """
    from .redis_client import set_cached_role
    
    async with async_session_factory() as session:
        result = await session.execute(select(User))
        users = result.scalars().all()
        
        count = 0
        for user in users:
            await set_cached_role(user.vk_id, user.role)
            count += 1
        
        logger.info("Preloaded %d user roles to Redis", count)
        return count


async def delete_user(vk_id: Union[int, str]) -> Tuple[bool, str]:
    """
    Удаляет пользователя из БД по VK ID.
    Redis-кэш обновится автоматически через триггер LISTEN/NOTIFY.
    VK ID может быть числом или строкой (короткая ссылка).
    
    Возвращает (успех, сообщение).
    """
    from sqlalchemy import delete as sql_delete
    
    vk_id_str = str(vk_id)
    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(User.vk_id == vk_id_str)
        )
        user = result.scalar_one_or_none()
        if user is None:
            return False, f"❌ Пользователь с VK ID {vk_id_str} не найден."
        
        await session.execute(sql_delete(User).where(User.id == user.id))
        await session.commit()
        logger.info("User deleted: vk_id=%s", vk_id_str)
        # Redis обновится через триггер (NOTIFY delete)
        return True, f"✅ Пользователь (VK ID: {vk_id_str}) удалён."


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
