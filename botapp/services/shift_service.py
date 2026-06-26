"""
Бизнес-логика управления сменами (SalesShift).
Реализует жизненный цикл смены из PDF-спецификации:
  открытие (с двойным подтверждением) -> закрытие (с документом) -> расчёт вариаций
"""
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import List, Optional, Tuple

from sqlalchemy import select, and_, func as sa_func
from sqlalchemy.ext.asyncio import AsyncSession

from botapp.config import config
from botapp.database import async_session_factory
from botapp.models.shift import SalesShift, ShiftDocument
from botapp.models.point import Point
from botapp.models.user import User
from botapp.models.supervisor_assignment import SupervisorAssignment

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
    user_id: int,
    real_balance: Decimal,
    document_path: str,
    document_name: str,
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
        await session.commit()
        await session.refresh(shift)

        variance_str = (
            var = shift.variance
            f"✅ Всё сходится!"
            if var == 0
            else (
                f"⚠️ Переплата: +{abs(shift.variance)} ₽"
                if shift.variance > 0
                else f"⚠️ Недостача: -{abs(shift.variance)} ₽"
            )
        )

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