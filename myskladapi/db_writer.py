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


def get_last_moysklad_date_sync() -> Optional[date]:
    """
    Возвращает максимальную дату записи МойСклад в БД (по started_at, где user_id IS NULL).
    Используется для определения последней даты при синхронизации с сервером.
    """
    from sqlalchemy import create_engine, func
    from sqlalchemy.orm import Session
    from botapp.config import config as bot_config

    engine = create_engine(bot_config.DATABASE_URL_SYNC)
    try:
        with Session(engine) as session:
            result = session.execute(
                select(func.max(SalesShift.started_at)).where(
                    SalesShift.user_id.is_(None)
                )
            ).scalar()
            if result:
                return result.date() if isinstance(result, datetime) else result
    except Exception as e:
        logger.warning("Не удалось получить последнюю дату из БД: %s", e)
    finally:
        engine.dispose()
    return None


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
        Проверяет, существует ли уже запись МойСклад (user_id IS NULL)
        для указанной точки за указанную дату (YYYY-MM-DD).
        Использует started_at для диапазона дня (closed_at может быть NULL).
        """
        try:
            shift_date = datetime.strptime(date_str[:10], "%Y-%m-%d")
        except (ValueError, IndexError):
            return False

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

    async def shift_exists_by_moysklad_id(self, moysklad_shift_id: str) -> bool:
        """
        Проверяет, существует ли уже запись с указанным moysklad_shift_id.
        Используется для избежания дубликатов по внешнему ID МойСклад.
        """
        if not moysklad_shift_id:
            return False

        result = await self.session.execute(
            select(SalesShift.id).where(
                SalesShift.moysklad_shift_id == moysklad_shift_id
            )
        )
        return result.first() is not None

    async def shift_exists_by_close_time(
        self, point_id: int, close_time: Optional[datetime]
    ) -> bool:
        """
        Проверяет, существует ли уже запись МойСклад для этой точки
        с таким же close_time (дубликат по времени закрытия).
        """
        if close_time is None:
            return False

        result = await self.session.execute(
            select(SalesShift.id).where(
                and_(
                    SalesShift.point_id == point_id,
                    SalesShift.user_id.is_(None),
                    SalesShift.closed_at == close_time,
                )
            )
        )
        return result.first() is not None

    async def save_shift(self, parsed: ParsedShift) -> Optional[int]:
        """
        Сохраняет одну смену в БД.
        Проверка дубликатов:
          1) по moysklad_shift_id (точный внешний ID)
          2) по point_id + close_time (для старых записей без moysklad_shift_id)

        Args:
            parsed: Распарсенные данные смены

        Returns:
            ID созданной записи или None при ошибке
        """
        try:
            # Проверка 1: дубликат по внешнему ID МойСклад
            if await self.shift_exists_by_moysklad_id(parsed.shift_id):
                logger.debug(
                    f"Смена {parsed.shift_id} для точки '{parsed.store_name}' уже существует (по moysklad_shift_id)"
                )
                return None

            # Проверка 2: дубликат по close_time (для записей где moysklad_shift_id = NULL)
            if await self.shift_exists_by_close_time(parsed.point_id, parsed.close_time):
                logger.debug(
                    f"Смена для точки '{parsed.store_name}' с close_time={parsed.close_time} уже существует"
                )
                return None

            shift = SalesShift(
                point_id=parsed.point_id,
                user_id=None,  # Данные из МойСклад без привязки к VK пользователю
                status="closed",
                started_at=parsed.open_time or datetime.now(),
                closed_at=parsed.close_time,
                total_sales=parsed.proceeds_cash + parsed.proceeds_no_cash,
                total_returns=Decimal("0.00"),
                proceeds_cash=parsed.proceeds_cash,
                proceeds_no_cash=parsed.proceeds_no_cash,
                moysklad_shift_id=parsed.shift_id,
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
        Сохраняет несколько смен. Каждая смена — отдельная транзакция
        (commit при успехе, rollback при ошибке), чтобы одна неудачная
        смена не абортила весь батч.

        Args:
            parsed_list: Список распарсенных смен

        Returns:
            Количество сохранённых записей
        """
        saved_count = 0
        for parsed in parsed_list:
            try:
                shift_id = await self.save_shift(parsed)
                if shift_id is not None:
                    await self.session.commit()
                    saved_count += 1
                else:
                    # save_shift вернула None (дубликат или ошибка) — откатываем
                    await self.session.rollback()
            except Exception:
                await self.session.rollback()
                logger.debug("Смена %s для %s пропущена (tx rollback)",
                             parsed.shift_id, parsed.store_name, exc_info=True)

        logger.info(f"Сохранено {saved_count} смен из {len(parsed_list)}")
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
