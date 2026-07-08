"""
Бизнес-логика управления торговыми точками и городами.
"""
import logging
from typing import List, Optional, Tuple

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import config
from ..database import async_session_factory
from ..models.city import City
from ..models.point import Point
from ..models.user import User
from ..models.supervisor_assignment import SupervisorAssignment
from ..models.user_assignment import UserAssignment

logger = logging.getLogger(__name__)


# --- Города ---

async def create_city(name: str) -> Tuple[bool, str, Optional[City]]:
    """Создаёт новый город."""
    async with async_session_factory() as session:
        # Проверка дубликатов
        result = await session.execute(
            select(City).where(City.name == name)
        )
        if result.scalar_one_or_none():
            return False, f"❌ Город '{name}' уже существует.", None

        city = City(name=name)
        session.add(city)
        await session.commit()
        await session.refresh(city)
        return True, f"✅ Город '{name}' создан (ID: {city.id}).", city


async def list_cities() -> List[City]:
    """Возвращает список всех городов."""
    async with async_session_factory() as session:
        result = await session.execute(select(City).order_by(City.name))
        return list(result.scalars().all())


# --- Торговые точки ---

async def create_point(
    code: str,
    name: str,
    city_id: int,
    address: Optional[str] = None,
) -> Tuple[bool, str, Optional[Point]]:
    """Создаёт новую торговую точку."""
    async with async_session_factory() as session:
        # Проверка кода
        result = await session.execute(select(Point).where(Point.code == code))
        if result.scalar_one_or_none():
            return False, f"❌ Точка с кодом '{code}' уже существует.", None

        # Проверка города
        result = await session.execute(select(City).where(City.id == city_id))
        if not result.scalar_one_or_none():
            return False, f"❌ Город с ID {city_id} не найден.", None

        point = Point(code=code, name=name, city_id=city_id, address=address)
        session.add(point)
        await session.commit()
        await session.refresh(point)
        return True, f"✅ Точка '{name}' ({code}) создана.", point


async def get_points_by_city(city_id: int) -> List[Point]:
    """Возвращает точки в городе."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Point).where(
                Point.city_id == city_id,
                Point.is_active == True,
            )
        )
        return list(result.scalars().all())


async def get_supervisor_points(supervisor_id: int) -> List[Tuple[City, List[Point]]]:
    """
    Возвращает иерархию город->точки для супервайзера.
    Если у супервайзера несколько городов — сначала выбирает город.
    """
    async with async_session_factory() as session:
        # ID городов, где есть точки супервайзера
        result = await session.execute(
            select(City, Point)
            .join(Point, Point.city_id == City.id)
            .join(SupervisorAssignment, SupervisorAssignment.point_id == Point.id)
            .where(SupervisorAssignment.supervisor_id == supervisor_id)
            .where(Point.is_active == True)
            .order_by(City.name, Point.name)
        )
        rows = result.all()

        # Группируем по городам
        city_points: dict[int, Tuple[City, List[Point]]] = {}
        for city, point in rows:
            if city.id not in city_points:
                city_points[city.id] = (city, [])
            city_points[city.id][1].append(point)

        return list(city_points.values())


async def assign_supervisor_to_point(
    supervisor_id: int,
    point_id: int,
) -> Tuple[bool, str]:
    """Назначает супервайзера на точку."""
    async with async_session_factory() as session:
        # Проверка существования
        result = await session.execute(
            select(SupervisorAssignment).where(
                SupervisorAssignment.supervisor_id == supervisor_id,
                SupervisorAssignment.point_id == point_id,
            )
        )
        if result.scalar_one_or_none():
            return False, "❌ Супервайзер уже назначен на эту точку."

        assignment = SupervisorAssignment(
            supervisor_id=supervisor_id,
            point_id=point_id,
        )
        session.add(assignment)
        await session.commit()
        return True, f"✅ Супервайзер (ID: {supervisor_id}) назначен на точку (ID: {point_id})."


async def assign_supervisor_to_city(
    supervisor_id: int,
    city_id: int,
) -> Tuple[bool, str]:
    """Назначает супервайзера на все точки города."""
    async with async_session_factory() as session:
        points = await get_points_by_city(city_id)
        if not points:
            return False, f"❌ В городе (ID: {city_id}) нет активных точек."

        count = 0
        for point in points:
            result = await session.execute(
                select(SupervisorAssignment).where(
                    SupervisorAssignment.supervisor_id == supervisor_id,
                    SupervisorAssignment.point_id == point.id,
                )
            )
            if not result.scalar_one_or_none():
                session.add(
                    SupervisorAssignment(
                        supervisor_id=supervisor_id,
                        point_id=point.id,
                    )
                )
                count += 1

        await session.commit()
        return True, f"✅ Супервайзер назначен на {count} точек в городе (ID: {city_id})."


async def get_user_point(user_id: int) -> Optional[Point]:
    """Возвращает точку, привязанную к пользователю (для продавца) через user_assignments."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Point)
            .join(UserAssignment, UserAssignment.point_id == Point.id)
            .where(
                UserAssignment.user_id == user_id,
                Point.is_active == True,
            )
        )
        return result.scalar_one_or_none()


async def get_all_points() -> List[Point]:
    """Возвращает все активные торговые точки (для админа)."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Point)
            .where(Point.is_active == True)
            .order_by(Point.name)
        )
        return list(result.scalars().all())


async def get_all_users() -> List:
    """Возвращает всех пользователей (для админа)."""
    from ..models.user import User
    async with async_session_factory() as session:
        result = await session.execute(
            select(User)
            .order_by(User.role, User.username)
        )
        return list(result.scalars().all())


async def get_city_by_id(city_id: int) -> Optional[City]:
    """Возвращает город по его ID."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(City).where(City.id == city_id)
        )
        return result.scalar_one_or_none()


async def get_point_by_id(point_id: int) -> Optional[Point]:
    """Возвращает точку по её ID."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(Point).where(Point.id == point_id)
        )
        return result.scalar_one_or_none()


# --- Управление привязками супервайзеров ---

async def remove_supervisor_from_point(supervisor_id: int, point_id: int) -> Tuple[bool, str]:
    """Удаляет привязку супервайзера к точке."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(SupervisorAssignment).where(
                SupervisorAssignment.supervisor_id == supervisor_id,
                SupervisorAssignment.point_id == point_id,
            )
        )
        assignment = result.scalar_one_or_none()
        if not assignment:
            return False, "❌ Привязка не найдена."
        await session.delete(assignment)
        await session.commit()
        return True, f"✅ Супервайзер (ID: {supervisor_id}) откреплён от точки (ID: {point_id})."


async def remove_supervisor_from_city(supervisor_id: int, city_id: int) -> Tuple[bool, str]:
    """Удаляет все привязки супервайзера к точкам города."""
    async with async_session_factory() as session:
        points = await get_points_by_city(city_id)
        if not points:
            return False, f"❌ В городе (ID: {city_id}) нет активных точек."
        point_ids = [p.id for p in points]
        result = await session.execute(
            select(SupervisorAssignment).where(
                SupervisorAssignment.supervisor_id == supervisor_id,
                SupervisorAssignment.point_id.in_(point_ids),
            )
        )
        assignments = list(result.scalars().all())
        if not assignments:
            return False, "❌ У супервайзера нет привязок к точкам этого города."
        for a in assignments:
            await session.delete(a)
        await session.commit()
        return True, f"✅ Супервайзер откреплён от {len(assignments)} точек в городе (ID: {city_id})."


async def get_all_supervisors() -> List[User]:
    """Возвращает всех супервайзеров."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(User)
            .where(User.role == config.ROLE_SUPERVISOR)
            .order_by(User.username)
        )
        return list(result.scalars().all())


async def get_supervisor_assignments(supervisor_id: int) -> List:
    """
    Возвращает список (Point, City) для всех точек, назначенных супервайзеру.
    """
    async with async_session_factory() as session:
        result = await session.execute(
            select(Point, City)
            .join(SupervisorAssignment, SupervisorAssignment.point_id == Point.id)
            .join(City, City.id == Point.city_id)
            .where(
                SupervisorAssignment.supervisor_id == supervisor_id,
                Point.is_active == True,
            )
            .order_by(City.name, Point.name)
        )
        return list(result.all())


async def get_all_assignments_grouped() -> List:
    """
    Возвращает всех супервайзеров с их точками, сгруппированно.
    """
    supervisors = await get_all_supervisors()
    result = []
    for sup in supervisors:
        points = await get_supervisor_assignments(sup.id)
        result.append((sup, points))
    return result
