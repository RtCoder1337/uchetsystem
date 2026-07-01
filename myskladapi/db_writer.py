"""
Запись распарсенных данных из МойСклад в PostgreSQL.
Использует существующую таблицу sales_shifts через SQLAlchemy.
"""
import logging
from datetime import datetime, date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import select, and_, delete
from sqlalchemy.ext.asyncio import AsyncSession

from botapp.database import async_session_factory
from botapp.models.shift import SalesShift
from botapp.models.point import Point
from myskladapi.parser import ParsedShift

logger = logging.getLogger(__name__)


def get_store_to_point_id_sync() -> Dict[str, int]:
    """
    Синхронное получение маппинга названий точек -> point_id.
    Используется в синхронном контексте (scheduler).
    """
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from botapp.config import config

    engine = create_engine(config.DATABASE_URL_SYNC)
    mapping: Dict[str, int] = {}
    try:
        with Session(engine) as session:
            points = session.execute(
                select(Point.id, Point.name)
            ).all()
            for point_id, name in points:
                mapping[name] = point_id
        logger.info(f"Загружено {len(mapping)} точек из БД")
    except Exception as e:
        logger.error(f"Ошибка загрузки точек из БД: {e}")
    finally:
        engine.dispose()
    return mapping


class MoySkladDBWriter:
    """Запись данных из МойСклад в PostgreSQL."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_store_to_point_id(self) -> Dict[str, int]:
        """
        Получает маппинг названий точек -> point_id из БД.
        """
        result = await self.session.execute(
            select(Point.id, Point.name)
        )
        mapping: Dict[str, int] = {
            name: point_id for point_id, name in result.all()
        }
        logger.info(f"Загружено {len(mapping)} точек из БД")
        return mapping

    async def shift_exists(self, point_id: int, date_str: str) -> bool:
        """
        Проверяет, существует ли уже запись смены для точки за указанную дату.
        Используется для избежания дубликатов.
        """
        try:
            shift_date = datetime.strptime(date_str[:10], "%Y-%m-%d")
        except (ValueError, IndexError):
            return False

        # Используем диапазон: записи, у которых started_at в пределах дня
        from sqlalchemy import func
        day_start = shift_date
        day_end = shift_date.replace(hour=23, minute=59, second=59)

        result = await self.session.execute(
            select(SalesShift.id).where(
                and_(
                    SalesShift.point_id == point_id,
                    SalesShift.started_at >= day_start,
                    SalesShift.started_at <= day_end,
                    SalesShift.user_id.is_(None),  # Только записи МойСклад
                )
            )
        )
        return result.first() is not None

    async def save_shift(self, parsed: ParsedShift) -> Optional[int]:
        """
        Сохраняет одну смену в БД.

        Args:
            parsed: Распарсенные данные смены

        Returns:
            ID созданной записи или None при ошибке
        """
        try:
            # Проверяем дубликат
            if await self.shift_exists(parsed.point_id, parsed.date):
                logger.debug(
                    f"Смена для точки {parsed.store_name} за {parsed.date} уже существует"
                )
                return None

            shift = SalesShift(
                point_id=parsed.point_id,
                user_id=None,  # Данные из МойСклад без привязки к VK пользователю
                status="closed",
                started_at=parsed.open_time or datetime.now(),
                closed_at=parsed.close_time,
                total_sales=parsed.total_sales,
                total_returns=Decimal("0.00"),
                proceeds_cash=parsed.proceeds_cash,
                proceeds_no_cash=parsed.proceeds_no_cash,
                start_balance=Decimal("0.00"),
            )

            self.session.add(shift)
            await self.session.flush()
            logger.info(
                f"Сохранена смена для точки '{parsed.store_name}' "
                f"(id={shift.id}, дата={parsed.date}, "
                f"продажи={parsed.total_sales})"
            )
            return shift.id

        except Exception as e:
            logger.error(
                f"Ошибка сохранения смены для точки {parsed.store_name}: {e}",
                exc_info=True,
            )
            return None

    async def save_shifts(self, parsed_list: List[ParsedShift]) -> int:
        """
        Сохраняет несколько смен в одной транзакции.

        Args:
            parsed_list: Список распарсенных смен

        Returns:
            Количество сохранённых записей
        """
        saved_count = 0
        try:
            for parsed in parsed_list:
                shift_id = await self.save_shift(parsed)
                if shift_id is not None:
                    saved_count += 1

            await self.session.commit()
            logger.info(f"Сохранено {saved_count} смен из {len(parsed_list)}")

        except Exception as e:
            await self.session.rollback()
            logger.error(f"Ошибка массового сохранения смен: {e}", exc_info=True)

        return saved_count

    async def clear_shifts_for_date(self, date_str: str) -> int:
        """
        Удаляет записи МойСклад за указанную дату (для перезаписи).

        Args:
            date_str: Дата в формате YYYY-MM-DD

        Returns:
            Количество удалённых записей
        """
        try:
            shift_date = datetime.strptime(date_str[:10], "%Y-%m-%d")
            day_start = shift_date
            day_end = shift_date.replace(hour=23, minute=59, second=59)
            # Сначала находим ID записей для удаления
            from sqlalchemy import func
            select_stmt = select(SalesShift.id).where(
                and_(
                    SalesShift.started_at >= day_start,
                    SalesShift.started_at <= day_end,
                    SalesShift.user_id.is_(None),
                )
            )
            ids_result = await self.session.execute(select_stmt)
            ids = [row[0] for row in ids_result.all()]
            
            if ids:
                delete_stmt = delete(SalesShift).where(SalesShift.id.in_(ids))
                await self.session.execute(delete_stmt)
            
            await self.session.commit()
            deleted = len(ids)
            logger.info(f"Удалено {deleted} записей за {date_str}")
            return deleted
        except Exception as e:
            await self.session.rollback()
            logger.error(f"Ошибка удаления записей за {date_str}: {e}")
            return 0
