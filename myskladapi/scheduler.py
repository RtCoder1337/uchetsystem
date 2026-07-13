"""
Планировщик для опроса данных из МойСклад каждые 2 минуты.
Бот запрашивает у сервера смены за вчерашний день через /api/v1/shifts?date=YYYY-MM-DD,
парсит и сохраняет в БД (с проверкой дубликатов).
"""
import asyncio
import logging
from datetime import datetime, timedelta

import aiohttp
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

logger = logging.getLogger(__name__)

SERVER_URL = "http://localhost:8000"


async def _fetch_shifts_for_date(date_str: str) -> dict:
    """Запрашивает смены за конкретную дату с сервера."""
    shifts_url = f"{SERVER_URL.rstrip('/')}/api/v1/shifts"
    logger.info("Запрашиваем смены за %s: %s?date=%s", date_str, shifts_url, date_str)

    async with aiohttp.ClientSession() as session:
        async with session.get(shifts_url, params={"date": date_str}) as response:
            response.raise_for_status()
            data = await response.json()

    if not data.get("success"):
        logger.warning("API shifts вернул ошибку: %s", data.get("message", "неизвестно"))
        return {}

    shifts = data.get("shifts", {})
    total = data.get("total", 0)
    logger.info("Получено %d смен из %d точек за %s", total, len(shifts), date_str)
    return shifts


async def _save_shifts(shifts_by_store: dict) -> int:
    """Парсит и сохраняет смены в БД. Возвращает количество сохранённых записей."""
    from myskladapi.db_writer import get_store_to_point_id_sync, MoySkladDBWriter
    from myskladapi.parser import MoySkladParser
    from botapp.database import async_session_factory

    store_to_point_id = get_store_to_point_id_sync()
    parser = MoySkladParser()
    parsed = parser.parse_shifts_grouped(shifts_by_store, store_to_point_id)

    if not parsed:
        logger.info("Нет смен для сохранения")
        return 0

    async with async_session_factory() as session:
        writer = MoySkladDBWriter(session)
        saved = await writer.save_shifts(parsed)
    return saved


async def poll_moysklad():
    """
    Опрашивает сервер МойСклад: запрашивает смены за вчерашний день,
    парсит и сохраняет в БД (проверка дубликатов в db_writer).
    """
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    logger.info("Polling МойСклад: запрашиваем смены за %s", yesterday)

    try:
        shifts_by_store = await _fetch_shifts_for_date(yesterday)
        if not shifts_by_store:
            logger.info("Polling: нет данных за %s", yesterday)
            return

        saved = await _save_shifts(shifts_by_store)
        if saved > 0:
            logger.info("Polling: сохранено %d новых записей за %s", saved, yesterday)
        else:
            logger.debug("Polling: все смены за %s уже есть в БД", yesterday)

    except Exception as e:
        logger.error("Ошибка polling МойСклад: %s", e, exc_info=True)


def create_scheduler() -> AsyncIOScheduler:
    """
    Создаёт и настраивает планировщик с задачей опроса каждые 2 минуты.

    Returns:
        Настроенный экземпляр AsyncIOScheduler
    """
    scheduler = AsyncIOScheduler()

    # Каждые 2 минуты опрашиваем сервер
    scheduler.add_job(
        poll_moysklad,
        trigger=IntervalTrigger(minutes=2),
        id="moysklad_poll_2min",
        name="Опрос данных МойСклад (каждые 2 мин)",
        replace_existing=True,
    )

    logger.info("Планировщик МойСклад настроен: опрос каждые 2 минуты")
    return scheduler