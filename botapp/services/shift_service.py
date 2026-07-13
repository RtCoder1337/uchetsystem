"""
Бизнес-логика управления сменами (SalesShift).
Реализует жизненный цикл смены из PDF-спецификации:
  открытие (с двойным подтверждением) -> закрытие (с документом) -> расчёт вариаций
"""
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional, Tuple

from sqlalchemy import select, func

from ..config import config
from ..database import async_session_factory
from ..models.shift import SalesShift, ShiftAction, ShiftDocument
from ..models.supervisor_assignment import SupervisorAssignment
from ..models.user import User

logger = logging.getLogger(__name__)


async def get_active_shift(point_id: int) -> Optional[SalesShift]:
    """Возвращает активную (открытую) смену для точки."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(SalesShift).where(
                SalesShift.point_id == point_id,
                SalesShift.status == config.SHIFT_STATUS_OPEN,
            )
        )
        return result.scalar_one_or_none()


async def open_shift(
    point_id: int,
    user_id: int,
    start_balance: Decimal = Decimal("0.00"),
) -> Tuple[bool, str, Optional[SalesShift]]:
    """
    Открывает новую смену.
    Возвращает (успех, сообщение, объект смены).
    """
    async with async_session_factory() as session:
        # Проверка: нет ли уже открытой смены на этой точке
        existing = await get_active_shift(point_id)
        if existing:
            return False, (
                f"❌ На точке уже открыта смена (ID: {existing.id}).\n"
                f"Сначала закройте текущую смену."
            ), None

        # Создаём новую смену
        shift = SalesShift(
            point_id=point_id,
            user_id=user_id,
            status=config.SHIFT_STATUS_OPEN,
            start_balance=start_balance,
        )
        session.add(shift)
        await session.flush()  # чтобы получить shift.id

        # Запись в журнал действий
        action = ShiftAction(
            shift_id=shift.id,
            user_id=user_id,
            point_id=point_id,
            action="open",
            note=f"Начальный баланс: {start_balance} ₽",
        )
        session.add(action)
        await session.commit()
        await session.refresh(shift)

        logger.info(
            "Shift opened: id=%d, point=%d, user=%d, balance=%s",
            shift.id, point_id, user_id, start_balance,
        )

        return True, (
            f"✅ Смена №{shift.id} успешно открыта!\n\n"
            f"📌 Точка: {point_id}\n"
            f"💰 Начальный баланс: {start_balance} ₽\n"
            f"🕐 Время: {shift.started_at.strftime('%H:%M %d.%m.%Y')}"
        ), shift


async def close_shift(
    shift_id: int,
    user_id: int,  # unused, kept for interface consistency
    real_balance: Decimal,
    document_path: str = "",
    document_name: str = "document",
    total_sales: Optional[Decimal] = None,
    total_returns: Optional[Decimal] = None,
) -> Tuple[bool, str, Optional[SalesShift]]:
    """
    Закрывает смену с обязательной загрузкой документа.
    Рассчитывает ожидаемый баланс и вариацию.
    """
    async with async_session_factory() as session:
        result = await session.execute(
            select(SalesShift).where(SalesShift.id == shift_id)
        )
        shift = result.scalar_one_or_none()

        if shift is None:
            return False, "❌ Смена не найдена.", None

        if shift.status == config.SHIFT_STATUS_CLOSED:
            return False, "❌ Смена уже закрыта.", None

        # Обновляем поля
        shift.status = config.SHIFT_STATUS_CLOSED
        shift.closed_at = datetime.now(timezone.utc)
        shift.real_balance = real_balance

        if total_sales is not None:
            shift.total_sales = total_sales
        if total_returns is not None:
            shift.total_returns = total_returns

        # Расчёт ожидаемого баланса:
        # expected = start_balance + total_sales + доплаты - total_returns
        expected = shift.start_balance
        if shift.total_sales:
            expected += shift.total_sales
        if shift.total_returns:
            expected -= shift.total_returns

        shift.expected_balance = expected
        shift.variance = real_balance - expected

        # Сохраняем документ
        doc = ShiftDocument(
            shift_id=shift_id,
            file_name=document_name,
            file_path=document_path,
            file_size_bytes=0,  # Можно заполнить позже
        )
        session.add(doc)

        # Запись в журнал действий
        action = ShiftAction(
            shift_id=shift_id,
            user_id=user_id,
            point_id=shift.point_id,
            action="close",
            note=f"Реальный баланс: {real_balance} ₽, вариация: {shift.variance} ₽",
        )
        session.add(action)
        await session.commit()
        await session.refresh(shift)
        var = shift.variance
        if var is None:
            variance_str = "❌ Вариация не рассчитана"
        elif var == Decimal(0):
            variance_str = "✅ Всё сходится!"
        elif var > Decimal(0):
            variance_str = f"⚠️ Переплата: +{abs(var)} ₽"
        else:
            variance_str = f"⚠️ Недостача: -{abs(var)} ₽"

        logger.info(
            "Shift closed: id=%d, expected=%s, real=%s, variance=%s",
            shift.id, shift.expected_balance, real_balance, shift.variance,
        )

        return True, (
            f"✅ Смена №{shift.id} закрыта!\n\n"
            f"📊 **Отчёт по смене:**\n"
            f"├ Начальный баланс: {shift.start_balance} ₽\n"
            f"├ Продажи: {shift.total_sales or 0} ₽\n"
            f"├ Возвраты: {shift.total_returns or 0} ₽\n"
            f"├ Ожидаемый баланс: {shift.expected_balance} ₽\n"
            f"├ Реальный баланс: {real_balance} ₽\n"
            f"└ Вариация: {shift.variance} ₽\n\n"
            f"📄 Документ: {document_name}\n"
            f"{'🟢' if shift.variance == 0 else '🟡'} {variance_str}"
        ), shift


async def get_shifts_for_supervisor(
    supervisor_id: int,
    limit: int = 10,
) -> List[SalesShift]:
    """
    Возвращает последние смены по точкам супервайзера.
    """
    async with async_session_factory() as session:
        # Все точки супервайзера
        subquery = select(SupervisorAssignment.point_id).where(
            SupervisorAssignment.supervisor_id == supervisor_id
        ).scalar_subquery()

        result = await session.execute(
            select(SalesShift)
            .where(SalesShift.point_id.in_(subquery))
            .order_by(SalesShift.started_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_shifts_for_supervisor_by_point(
    supervisor_id: int,
    point_id: int,
    limit: int = 20,
) -> Tuple[List[SalesShift], Decimal]:
    """
    Возвращает смены для конкретной точки супервайзера + общий доход по точке.
    """
    async with async_session_factory() as session:
        # Проверяем, что точка принадлежит супервайзеру
        check = await session.execute(
            select(SupervisorAssignment).where(
                SupervisorAssignment.supervisor_id == supervisor_id,
                SupervisorAssignment.point_id == point_id,
            )
        )
        if not check.scalar_one_or_none():
            return [], Decimal("0.00")

        result = await session.execute(
            select(SalesShift)
            .where(SalesShift.point_id == point_id)
            .order_by(SalesShift.started_at.desc())
            .limit(limit)
        )
        shifts = list(result.scalars().all())
    return shifts, await get_point_total_profit(point_id)


async def get_supervisor_points_with_income(
    supervisor_id: int,
) -> List[Tuple]:
    """
    Возвращает список (Point, Decimal total_income) для всех точек супервайзера.
    Доход = SUM(proceeds_cash) + SUM(proceeds_no_cash) — два отдельных SELECT, сложение в Python.
    """
    from ..models.point import Point

    async with async_session_factory() as session:
        # Все точки супервайзера
        result = await session.execute(
            select(Point)
            .join(SupervisorAssignment, SupervisorAssignment.point_id == Point.id)
            .where(
                SupervisorAssignment.supervisor_id == supervisor_id,
                Point.is_active == True,
            )
            .order_by(Point.name)
        )
        points = list(result.scalars().all())

        # Для каждой точки считаем общий доход (два отдельных SUM)
        result = []
        for point in points:
            cash_r = await session.execute(
                select(func.coalesce(func.sum(SalesShift.proceeds_cash), Decimal("0.00")))
                .where(
                    SalesShift.point_id == point.id,
                    SalesShift.user_id.is_(None),
                )
            )
            no_cash_r = await session.execute(
                select(func.coalesce(func.sum(SalesShift.proceeds_no_cash), Decimal("0.00")))
                .where(
                    SalesShift.point_id == point.id,
                    SalesShift.user_id.is_(None),
                )
            )
            cash_sum = cash_r.scalar()
            no_cash_sum = no_cash_r.scalar()
            total_income = (
                Decimal(str(cash_sum)) if cash_sum is not None else Decimal("0.00")
            ) + (
                Decimal(str(no_cash_sum)) if no_cash_sum is not None else Decimal("0.00")
            )
            result.append((point, total_income))

        return result


async def get_users_for_supervisor(supervisor_id: int) -> List[User]:
    """
    Возвращает всех пользователей, которые работали смены на точках супервайзера.
    """
    async with async_session_factory() as session:
        # Точки супервайзера
        points_subq = select(SupervisorAssignment.point_id).where(
            SupervisorAssignment.supervisor_id == supervisor_id
        ).scalar_subquery()

        # Пользователи, которые открывали смены на этих точках
        result = await session.execute(
            select(User)
            .join(SalesShift, SalesShift.user_id == User.id)
            .where(SalesShift.point_id.in_(points_subq))
            .where(User.id.isnot(None))
            .distinct()
            .order_by(User.username)
        )
        return list(result.scalars().all())


async def get_user_shifts_for_supervisor(
    user_id: int,
    supervisor_id: int,
    limit: int = 20,
) -> Tuple[List[SalesShift], Decimal]:
    """
    Возвращает смены конкретного пользователя на точках супервайзера + общая выручка.
    """
    async with async_session_factory() as session:
        # Точки супервайзера
        points_subq = select(SupervisorAssignment.point_id).where(
            SupervisorAssignment.supervisor_id == supervisor_id
        ).scalar_subquery()

        result = await session.execute(
            select(SalesShift)
            .where(
                SalesShift.user_id == user_id,
                SalesShift.point_id.in_(points_subq),
            )
            .order_by(SalesShift.started_at.desc())
            .limit(limit)
        )
        shifts = list(result.scalars().all())
        return shifts, await get_user_total_profit(user_id)


async def get_shifts_for_user(
    user_id: int,
    limit: int = 10,
) -> List[SalesShift]:
    """Возвращает последние смены пользователя."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(SalesShift)
            .where(SalesShift.user_id == user_id)
            .order_by(SalesShift.started_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_all_shifts(limit: int = 20) -> List[SalesShift]:
    """Возвращает последние смены по всем точкам (для админа)."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(SalesShift)
            .order_by(SalesShift.started_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_shifts_by_date(date_str: str) -> List[SalesShift]:
    """Возвращает смены за конкретную дату."""
    from datetime import datetime
    try:
        day_start = datetime.strptime(date_str, "%Y-%m-%d")
        day_end = day_start.replace(hour=23, minute=59, second=59)
    except ValueError:
        return []

    async with async_session_factory() as session:
        result = await session.execute(
            select(SalesShift)
            .where(
                SalesShift.started_at >= day_start,
                SalesShift.started_at <= day_end,
            )
            .order_by(SalesShift.point_id)
        )
        return list(result.scalars().all())


async def get_shifts_for_point(point_id: int, limit: int = 10) -> List[SalesShift]:
    """Возвращает последние смены по конкретной точке."""
    async with async_session_factory() as session:
        result = await session.execute(
            select(SalesShift)
            .where(SalesShift.point_id == point_id)
            .order_by(SalesShift.started_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_point_total_profit(point_id: int) -> Decimal:
    """
    Возвращает общую выручку: SUM(proceeds_cash) + SUM(proceeds_no_cash)
    только по записям МойСклад (user_id IS NULL) для указанной точки.
    Два отдельных SELECT, сложение — в Python.
    """
    async with async_session_factory() as session:
        cash_result = await session.execute(
            select(func.coalesce(func.sum(SalesShift.proceeds_cash), Decimal("0.00")))
            .where(
                SalesShift.point_id == point_id,
                SalesShift.user_id.is_(None),
            )
        )
        no_cash_result = await session.execute(
            select(func.coalesce(func.sum(SalesShift.proceeds_no_cash), Decimal("0.00")))
            .where(
                SalesShift.point_id == point_id,
                SalesShift.user_id.is_(None),
            )
        )
        cash_sum = cash_result.scalar()
        no_cash_sum = no_cash_result.scalar()
        return (
            Decimal(str(cash_sum)) if cash_sum is not None else Decimal("0.00")
        ) + (
            Decimal(str(no_cash_sum)) if no_cash_sum is not None else Decimal("0.00")
        )


async def get_user_total_profit(user_id: int) -> Decimal:
    """
    Возвращает общую выручку пользователя: SUM(proceeds_cash) + SUM(proceeds_no_cash)
    по записям МойСклад (user_id IS NULL) на точке, закреплённой за пользователем.
    """
    from ..services.point_service import get_user_point

    point = await get_user_point(user_id)
    if not point:
        return Decimal("0.00")

    return await get_point_total_profit(point.id)


async def get_shift_stats() -> dict:
    """Возвращает сводную статистику по всем сменам."""
    from sqlalchemy import func

    async with async_session_factory() as session:
        total = await session.execute(select(func.count(SalesShift.id)))
        total_count = total.scalar() or 0

        open_count_result = await session.execute(
            select(func.count(SalesShift.id)).where(
                SalesShift.status == config.SHIFT_STATUS_OPEN
            )
        )
        open_count = open_count_result.scalar() or 0

        closed_count_result = await session.execute(
            select(func.count(SalesShift.id)).where(
                SalesShift.status == config.SHIFT_STATUS_CLOSED
            )
        )
        closed_count = closed_count_result.scalar() or 0

        cash_result = await session.execute(
            select(func.coalesce(func.sum(SalesShift.proceeds_cash), Decimal("0.00")))
            .where(SalesShift.user_id.is_(None))
        )
        no_cash_result = await session.execute(
            select(func.coalesce(func.sum(SalesShift.proceeds_no_cash), Decimal("0.00")))
            .where(SalesShift.user_id.is_(None))
        )
        cash_sum = cash_result.scalar()
        no_cash_sum = no_cash_result.scalar()
        total_cash = Decimal(str(cash_sum)) if cash_sum is not None else Decimal("0.00")
        total_no_cash = Decimal(str(no_cash_sum)) if no_cash_sum is not None else Decimal("0.00")
        total_sales = total_cash + total_no_cash

        return {
            "total": total_count,
            "open": open_count,
            "closed": closed_count,
            "total_cash": float(total_cash),
            "total_no_cash": float(total_no_cash),
            "total_sales": float(total_sales),
        }
