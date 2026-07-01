"""
Автономный скрипт для запроса данных из МойСклад и записи в PostgreSQL.

Использование:
    python -m myskladapi.fetch_and_save --date 2026-06-28
    python -m myskladapi.fetch_and_save  # за вчерашний день

При запуске без аргумента --date будет взята вчерашняя дата.
Этот скрипт вызывается планировщиком ежедневно в 2:00.
"""
import argparse
import asyncio
import logging
import sys
from datetime import datetime, timedelta

from myskladapi.client import MoySkladClient
from myskladapi.parser import MoySkladParser
from myskladapi.db_writer import get_store_to_point_id_sync

logger = logging.getLogger(__name__)


def parse_args() -> argparse.Namespace:
    """Парсит аргументы командной строки."""
    parser = argparse.ArgumentParser(
        description="Запрос данных из МойСклад и запись в PostgreSQL"
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Дата в формате YYYY-MM-DD (по умолчанию: вчера)",
    )
    parser.add_argument(
        "--serer-url",
        type=str,
        default="http://localhost:8000",
        help="URL сервера МойСклад API (по умолчанию: http://localhost:8000)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Подробное логирование",
    )
    return parser.parse_args()


async def fetch_and_save(date_str: str, server_url: str = "http://localhost:8000") -> int:
    """
    Основная функция: запрос данных -> парсинг -> запись в БД.

    Args:
        date_str: Дата в формате YYYY-MM-DD
        server_url: URL сервера МойСклад API

    Returns:
        Количество сохранённых записей
    """
    logger.info(f"Начинаем сбор данных за {date_str}")

    # 1. HTTP клиент к серверу МойСклад
    client = MoySkladClient(base_url=server_url)

    # 2. Проверяем, доступен ли сервер
    try:
        status = client.get_status()
        logger.info(f"Сервер МойСклад доступен: {status.get('last_collection', 'N/A')}")
    except Exception as e:
        logger.error(f"Сервер МойСклад недоступен: {e}")
        return 0

    # 3. Получаем смены за указанную дату
    try:
        shifts_by_store = client.get_shifts(date=date_str)
        logger.info(f"Получено {sum(len(v) for v in shifts_by_store.values())} смен "
                     f"из {len(shifts_by_store)} точек за {date_str}")
    except Exception as e:
        logger.error(f"Ошибка получения смен: {e}")
        return 0

    if not shifts_by_store:
        logger.info(f"Нет данных за {date_str}")
        return 0

    # 4. Получаем маппинг точек из БД
    store_to_point_id = get_store_to_point_id_sync()
    logger.info(f"Загружено {len(store_to_point_id)} точек из БД")

    # 5. Парсим данные
    parser = MoySkladParser()
    parsed_shifts = parser.parse_shifts_grouped(shifts_by_store, store_to_point_id)
    logger.info(f"Распарсено {len(parsed_shifts)} смен")

    if not parsed_shifts:
        logger.warning("Нет смен для записи после парсинга")
        return 0

    # 6. Записываем в БД
    from botapp.database import async_session_factory
    from myskladapi.db_writer import MoySkladDBWriter

    async def _save():
        async with async_session_factory() as session:
            writer = MoySkladDBWriter(session)
            saved = await writer.save_shifts(parsed_shifts)
            return saved

    saved_count = await _save()
    logger.info(f"Сбор данных за {date_str} завершён: сохранено {saved_count} записей")
    return saved_count


def main():
    """Точка входа для командной строки."""
    args = parse_args()

    # Настройка логирования
    log_level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Определяем дату
    if args.date:
        date_str = args.date
    else:
        date_str = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    logger.info(f"Запуск сбора данных за {date_str}")

    # Запускаем
    result = asyncio.run(fetch_and_save(date_str, args.serer_url))

    logger.info(f"Результат: сохранено {result} записей")
    sys.exit(0 if result > 0 else 1)


if __name__ == "__main__":
    main()