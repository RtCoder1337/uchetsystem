"""
HTTP клиент к локальному серверу МойСклад (localhost:8000).
Предоставляет методы для запроса данных о продажах по датам.
"""
import logging
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

# Адрес по умолчанию для локального сервера МойСклад
DEFAULT_BASE_URL = "http://localhost:8000"


class MoySkladClient:
    """Синхронный HTTP клиент для API сервера МойСклад."""

    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _get(self, endpoint: str, params: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        """Выполняет GET запрос к серверу."""
        url = f"{self.base_url}/{endpoint.lstrip('/')}"
        logger.debug(f"GET {url} params={params}")

        with httpx.Client(timeout=self.timeout) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()

        if not data.get("success"):
            logger.error(f"API вернул ошибку: {data}")
            raise RuntimeError(f"API error: {data.get('message', 'unknown')}")

        return data

    def get_stores(self) -> List[str]:
        """
        Получить список всех точек продаж.
        GET /api/v1/stores
        """
        data = self._get("/api/v1/stores")
        return data.get("stores", [])

    def get_sales(self, date: str, store: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Получить продажи за указанную дату.
        GET /api/v1/sales?date=YYYY-MM-DD&store=...

        Args:
            date: Дата в формате YYYY-MM-DD
            store: Название точки (опционально)

        Returns:
            Список записей о продажах
        """
        params = {"date": date}
        if store:
            params["store"] = store

        data = self._get("/api/v1/sales", params=params)
        return data.get("sales", [])

    def get_shifts(self, date: str) -> Dict[str, List[Dict[str, Any]]]:
        """
        Получить смены, сгруппированные по точкам, за дату.
        GET /api/v1/shifts?date=YYYY-MM-DD

        Args:
            date: Дата в формате YYYY-MM-DD

        Returns:
            Словарь {название_точки: [список смен]}
        """
        data = self._get("/api/v1/shifts", params={"date": date})
        return data.get("shifts", {})

    def get_status(self) -> Dict[str, Any]:
        """
        Получить статус сервера.
        GET /api/v1/status
        """
        return self._get("/api/v1/status")

    def get_cities(self) -> List[str]:
        """
        Получить список городов.
        GET /api/v1/cities
        """
        data = self._get("/api/v1/cities")
        return data.get("cities", [])