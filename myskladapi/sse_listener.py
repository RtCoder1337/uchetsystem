"""
SSE-слушатель для получения событий об обновлении данных с сервера МойСклад.

Подключается к GET /api/v1/events, ждёт событие collection_completed,
выдерживает задержку 10 секунд и затем возвращает управление вызывающему коду.

Перед SSE-подключением выполняет синхронизацию: вызывает /api/v1/sync
с датой последних данных бота и подтягивает пропущенные смены.
"""
import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, AsyncIterator, Dict, List, Optional

import aiohttp

logger = logging.getLogger(__name__)

# Задержка (сек) после получения события перед запросом свежих данных
FETCH_DELAY_SECONDS = 10
# Таймаут SSE-подключения (сек) — если за это время не пришло событие, выходим
SSE_TIMEOUT_SECONDS = 120


from collections.abc import Callable, Awaitable


async def sync_catchup(
    server_url: str,
    last_date: str,
    process_date_fn: Callable[[str, Dict[str, List[Dict[str, Any]]]], Awaitable[int]],
) -> int:
    """
    Синхронизация: запрашивает у сервера список новых дат через /api/v1/sync
    и для каждой даты (по возрастанию) вызывает process_date_fn для обработки смен.

    Даты обрабатываются строго последовательно: сначала самая старая,
    затем более новые — каждая дата проходит полный цикл fetch → parse → save
    перед переходом к следующей.

    Args:
        server_url: URL сервера (например, http://localhost:8000)
        last_date: Последняя дата данных у бота в формате YYYY-MM-DD
        process_date_fn: async-функция, принимающая дату и словарь смен,
                         возвращает количество сохранённых записей

    Returns:
        Общее количество сохранённых записей по всем датам
    """
    sync_url = f"{server_url.rstrip('/')}/api/v1/sync"
    shifts_url = f"{server_url.rstrip('/')}/api/v1/shifts"

    logger.info("Синхронизация с сервером: запрос дат новее %s", last_date)

    async with aiohttp.ClientSession() as session:
        # 1. Запрашиваем список новых дат
        try:
            async with session.get(sync_url, params={"last_date": last_date}) as resp:
                resp.raise_for_status()
                sync_data = await resp.json()
        except aiohttp.ClientError as e:
            logger.error("Ошибка при вызове /api/v1/sync: %s", e)
            return 0

        if not sync_data.get("success"):
            logger.error("API sync вернул ошибку: %s", sync_data)
            return 0

        new_dates: List[str] = sync_data.get("new_dates", [])
        has_new = sync_data.get("has_new_data", False)

        if not has_new or not new_dates:
            logger.info("Нет новых дат после %s — синхронизация не требуется", last_date)
            return 0

        # Сортируем по возрастанию: от самой старой к самой новой
        new_dates_sorted = sorted(new_dates)

        logger.info(
            "Найдено %d новых дат: %s. Обрабатываем последовательно...",
            len(new_dates_sorted),
            ", ".join(new_dates_sorted),
        )

        # 2. Для каждой даты (по возрастанию): fetch → process → следующая дата
        total_saved = 0
        for date_str in new_dates_sorted:
            logger.info("Обработка даты %s...", date_str)
            try:
                shifts = await _fetch_shifts(session, shifts_url, date_str)
                if not shifts:
                    logger.info("Нет смен за %s — пропускаем", date_str)
                    continue

                saved = await process_date_fn(date_str, shifts)
                total_saved += saved
                logger.info("Дата %s обработана: сохранено %d записей", date_str, saved)
            except Exception as e:
                logger.error("Ошибка обработки даты %s: %s", date_str, e)

    logger.info(
        "Синхронизация завершена: обработано %d дат, всего сохранено %d записей",
        len(new_dates_sorted),
        total_saved,
    )
    return total_saved


async def sse_event_stream(server_url: str) -> AsyncIterator[Dict[str, Any]]:
    """
    Долгоживущий асинхронный генератор SSE-событий.
    Держит одно соединение, при разрыве переподключается.

    Выдаёт события в формате:
    {
        "event": "collection_completed" | "no_new_data" | "collection_error",
        "data": {...},
        "timestamp": "2026-07-08T12:00:00"
    }

    Args:
        server_url: URL сервера (например, http://localhost:8000)

    Yields:
        Словари с событиями
    """
    sse_url = f"{server_url.rstrip('/')}/api/v1/events"
    RETRY_DELAY = 10  # секунд между переподключениями

    logger.info("SSE-стрим запущен: %s", sse_url)

    while True:
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=0)  # без таймаута
            ) as session:
                async with session.get(sse_url) as response:
                    response.raise_for_status()

                    current_data = ""
                    async for line_bytes in response.content:
                        line = line_bytes.decode("utf-8").rstrip("\n").rstrip("\r")

                        if line == "":
                            if current_data:
                                try:
                                    payload = json.loads(current_data)
                                    logger.debug("SSE событие: %s", payload.get("event"))
                                    yield payload
                                except json.JSONDecodeError as e:
                                    logger.warning("SSE parse error: %s", e)
                                finally:
                                    current_data = ""
                        elif line.startswith("data: "):
                            current_data = line[6:]

                    logger.warning("SSE-стрим закрыт сервером, переподключение через %d сек", RETRY_DELAY)
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as e:
            logger.error("SSE-ошибка: %s. Переподключение через %d сек", e, RETRY_DELAY)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("SSE-неожиданная ошибка: %s. Переподключение через %d сек", e, RETRY_DELAY)

        await asyncio.sleep(RETRY_DELAY)


async def wait_for_collection_and_fetch(
    server_url: str,
    date_str: str,
    last_date: Optional[str] = None,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Слушает SSE-события от сервера МойСклад, ждёт collection_completed,
    выдерживает задержку FETCH_DELAY_SECONDS и запрашивает свежие смены.

    Args:
        server_url: URL сервера (например, http://localhost:8000)
        date_str: Дата для запроса смен в формате YYYY-MM-DD

    Returns:
        Словарь {название_точки: [список смен]}

    Raises:
        RuntimeError: Если сервер недоступен или событие не получено
    """
    sse_url = f"{server_url.rstrip('/')}/api/v1/events"
    shifts_url = f"{server_url.rstrip('/')}/api/v1/shifts"

    logger.info(
        "Подключаемся к SSE: %s (таймаут %d сек, задержка после события %d сек)",
        sse_url,
        SSE_TIMEOUT_SECONDS,
        FETCH_DELAY_SECONDS,
    )

    timeout = aiohttp.ClientTimeout(total=SSE_TIMEOUT_SECONDS)

    async with aiohttp.ClientSession(timeout=timeout) as session:
        try:
            async with session.get(sse_url) as response:
                response.raise_for_status()

                # Читаем SSE-стрим построчно
                current_data = ""
                async for line_bytes in response.content:
                    line = line_bytes.decode("utf-8").rstrip("\n").rstrip("\r")

                    # Пустая строка — конец сообщения SSE
                    if line == "":
                        if current_data:
                            try:
                                payload = json.loads(current_data)
                                event_type = payload.get("event", "")
                                event_data = payload.get("data", {})

                                logger.info("SSE событие: %s", event_type)

                                if event_type == "collection_completed":
                                    logger.info(
                                        "Получено collection_completed: обработано %s смен, "
                                        "точки: %s. Ждём %d сек...",
                                        event_data.get("shifts_processed", 0),
                                        event_data.get("stores", []),
                                        FETCH_DELAY_SECONDS,
                                    )
                                    await asyncio.sleep(FETCH_DELAY_SECONDS)

                                    # Запрашиваем свежие данные
                                    shifts = await _fetch_shifts(session, shifts_url, date_str)
                                    return shifts

                                elif event_type == "no_new_data":
                                    logger.info(
                                        "Нет новых данных: %s",
                                        event_data.get("reason", "неизвестная причина"),
                                    )
                                    return {}

                                elif event_type == "collection_error":
                                    logger.error(
                                        "Сервер сообщил об ошибке сбора: %s",
                                        event_data.get("error", "неизвестная ошибка"),
                                    )
                                    raise RuntimeError(
                                        f"Ошибка сбора данных на сервере: "
                                        f"{event_data.get('error', 'неизвестно')}"
                                    )

                            except json.JSONDecodeError as e:
                                logger.warning("Не удалось распарсить SSE данные: %s", e)
                            finally:
                                current_data = ""
                    elif line.startswith("data: "):
                        # SSE формат: "data: {...}"
                        current_data = line[6:]  # Убираем "data: "
                    else:
                        # Игнорируем другие поля (event:, id:, комментарии)
                        pass

                logger.warning("SSE-стрим закрыт сервером без collection_completed")

        except aiohttp.ClientError as e:
            logger.error("Ошибка подключения к SSE: %s", e)
            raise RuntimeError(f"Не удалось подключиться к SSE на {sse_url}: {e}") from e

    # Если дошли сюда — событие не получено
    raise RuntimeError(
        f"Событие collection_completed не получено в течение {SSE_TIMEOUT_SECONDS} сек"
    )


async def _fetch_shifts(
    session: aiohttp.ClientSession,
    shifts_url: str,
    date_str: str,
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Делает GET-запрос к /api/v1/shifts и возвращает сгруппированные смены.

    Args:
        session: aiohttp сессия
        shifts_url: Полный URL эндпоинта shifts
        date_str: Дата в формате YYYY-MM-DD

    Returns:
        Словарь {название_точки: [список смен]}
    """
    logger.info("Запрашиваем свежие смены: %s?date=%s", shifts_url, date_str)

    async with session.get(shifts_url, params={"date": date_str}) as response:
        response.raise_for_status()
        data = await response.json()

    if not data.get("success"):
        raise RuntimeError(
            f"API shifts вернул ошибку: {data.get('message', 'неизвестно')}"
        )

    shifts = data.get("shifts", {})
    total = data.get("total", 0)
    logger.info("Получено %d смен из %d точек", total, len(shifts))
    return shifts