"""
Парсер данных из МойСклад.
Преобразует сырые JSON данные из API сервера в структуры для записи в БД.
Сопоставляет названия точек продаж с таблицей points.
"""
import logging
from dataclasses import dataclass, asdict, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass
class ParsedShift:
    """Распарсенные данные смены для записи в БД."""
    point_id: int
    store_name: str
    shift_id: str  # Внешний ID из МойСклад
    date: str  # YYYY-MM-DD
    open_time: Optional[datetime] = None
    close_time: Optional[datetime] = None
    counterparty: Optional[str] = None
    total_sales: Decimal = Decimal("0.00")
    total_discount: Decimal = Decimal("0.00")
    proceeds_cash: Decimal = Decimal("0.00")
    proceeds_no_cash: Decimal = Decimal("0.00")
    received_cash: Decimal = Decimal("0.00")
    received_no_cash: Decimal = Decimal("0.00")
    kkt_reg_num: Optional[str] = None
    fn_number: Optional[str] = None
    fiscal_doc_number: Optional[str] = None
    fiscal_doc_sign: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class MoySkladParser:
    """Парсит данные из МойСклад в структуры для записи в БД."""

    @staticmethod
    def _kopecks_to_rubles(value: Optional[float]) -> Decimal:
        """Конвертирует копейки в рубли."""
        if value is None:
            return Decimal("0.00")
        return Decimal(str(round(value / 100.0, 2)))

    @staticmethod
    def _parse_date(date_str: Optional[str]) -> Optional[datetime]:
        """Парсит дату из строки ISO формата."""
        if not date_str:
            return None
        try:
            # Формат: 2026-06-28 14:30:00 или 2026-06-28T14:30:00
            date_str_clean = date_str.replace("T", " ")
            if len(date_str_clean) >= 19:
                return datetime.strptime(date_str_clean[:19], "%Y-%m-%d %H:%M:%S")
            elif len(date_str_clean) >= 10:
                return datetime.strptime(date_str_clean[:10], "%Y-%m-%d")
        except (ValueError, IndexError):
            logger.warning(f"Не удалось распарсить дату: {date_str}")
        return None

    def parse_sale_record(self, record: Dict[str, Any], point_id: int) -> Optional[ParsedShift]:
        """
        Парсит одну запись о продаже из ответа API.

        Args:
            record: Словарь с данными смены из API /api/v1/sales
            point_id: ID точки продаж в БД

        Returns:
            ParsedShift или None при ошибке
        """
        try:
            shift_id = record.get("shift_id", "")
            if not shift_id:
                logger.warning("Запись без shift_id, пропускаем")
                return None

            store_name = record.get("store_name", "Неизвестная точка")
            date = record.get("date", "")[:10] if record.get("date") else ""

            # Парсим времена
            close_time = self._parse_date(record.get("close_time"))
            open_time = self._parse_date(record.get("open_time"))

            # Суммы (from shift_meta - уже в рублях после парсинга сервером)
            total_sales = Decimal(str(record.get("total_sales", 0)))
            total_discount = Decimal(str(record.get("total_discount", 0)))

            # Кассовые данные
            proceeds_cash = Decimal(str(record.get("proceeds_cash", 0)))
            proceeds_no_cash = Decimal(str(record.get("proceeds_no_cash", 0)))
            received_cash = Decimal(str(record.get("received_cash", 0)))
            received_no_cash = Decimal(str(record.get("received_no_cash", 0)))

            return ParsedShift(
                point_id=point_id,
                store_name=store_name,
                shift_id=shift_id,
                date=date,
                open_time=open_time,
                close_time=close_time,
                counterparty=record.get("counterparty"),
                total_sales=total_sales,
                total_discount=total_discount,
                proceeds_cash=proceeds_cash,
                proceeds_no_cash=proceeds_no_cash,
                received_cash=received_cash,
                received_no_cash=received_no_cash,
                kkt_reg_num=record.get("kkt_reg_num"),
                fn_number=record.get("fn_number"),
                fiscal_doc_number=record.get("fiscal_doc_number"),
                fiscal_doc_sign=record.get("fiscal_doc_sign"),
            )

        except Exception as e:
            logger.error(f"Ошибка парсинга записи: {e}", exc_info=True)
            return None

    def parse_shifts_grouped(
        self,
        shifts_by_store: Dict[str, List[Dict[str, Any]]],
        store_to_point_id: Dict[str, int],
    ) -> List[ParsedShift]:
        """
        Парсит смены, сгруппированные по точкам продаж.

        Args:
            shifts_by_store: Словарь {store_name: [список смен]}
            store_to_point_id: Словарь {store_name: point_id}

        Returns:
            Список ParsedShift
        """
        results: List[ParsedShift] = []
        for store_name, records in shifts_by_store.items():
            point_id = store_to_point_id.get(store_name)
            if point_id is None:
                logger.warning(
                    f"Точка '{store_name}' не найдена в БД. Пропускаем {len(records)} записей"
                )
                continue

            for record in records:
                parsed = self.parse_sale_record(record, point_id)
                if parsed:
                    results.append(parsed)

        logger.info(
            f"Распарсено {len(results)} смен из {len(shifts_by_store)} точек"
        )
        return results