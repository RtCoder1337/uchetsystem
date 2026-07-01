"""
Планировщик для ежедневного сбора данных из МойСклад.
Запускается в 2:00 ночи каждый день.
"""
import asyncio
import logging
import sys
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

logger = logging.getLogger(__name__)


async def daily_moysklad_collect():
    """
    Ежедневный сбор данных из МойСклад.
    Запрашивает данные за вчерашний день, парсит и сохраняет в БД.
    Запускается автоматически в 2:00.
    """
    # Дата = вчера
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    logger.info(f"=== Ежедневный сбор данных МойСклад за {yesterday} ===")

    try:
        from myskladapi.fetch_and_save import fetch_and_save

        saved = await fetch_and_save(date_str=yesterday)
        logger.info(f"Ежедневный сбор завершён: сохранено {saved} записей")
        return saved
    except Exception as e:
        logger.error(f"Ошибка ежедневного сбора: {e}", exc_info=True)
        return 0


def create_scheduler() -> AsyncIOScheduler:
    """
    Создаёт и настраивает планировщик с задачей сбора данных.

    Returns:
        Настроенный экземпляр AsyncIOScheduler
    """
    scheduler = AsyncIOScheduler()

    # Добавляем задачу: каждый день в 02:00
    scheduler.add_job(
        daily_moysklad_collect,
        trigger=CronTrigger(hour=2, minute=0),
        id="daily_moysklad_collect",
        name="Ежедневный сбор данных из МойСклад",
        replace_existing=True,
        misfire_grace_time=3600,  # 1 час на выполнение после пропуска
    )

    logger.info("Планировщик МойСклад настроен: ежедневно в 02:00")
    return scheduler