"""
SSE-слушатель для получения событий об обновлении данных с сервера МойСклад.

Подключается к GET /api/v1/events, ждёт событие collection_completed,
выдерживает задержку 10 секунд и затем возвращает управление вызывающему коду.
"""
import asyncio
import json
import logging
from typing import Any, Dict, List

import aiohttp

logger = logging.getLogger(__name__)

# Задержка (сек) после получения события перед запросом свежих данных
FETCH_DELAY_SECONDS = 10
# Таймаут SSE-подключения (сек) — если за это время не пришло событие, выходим
SSE_TIMEOUT_SECONDS = 120


async def wait_for_collection_and_fetch(
    server_url: str,
    date_str: str,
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