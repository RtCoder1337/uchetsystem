"""
Построитель inline-клавиатур VK для бота.
Поддерживает только callback-кнопки (inline).
Клавиатура сериализуется в JSON, готовый для VK API.
Включает поддержку пагинации для списков >10 элементов.
"""

import json
from typing import List, Optional, Dict, Any, Callable, Tuple

# VK API limit: max 10 rows for inline keyboards
MAX_KEYBOARD_ROWS = 10
ITEMS_PER_PAGE = 9  # 9 items + 1 nav row = 10 rows max


class VKKeyboard:
    """
    Построитель inline-клавиатур VK.
    Генерирует структуру, готовую к json.dumps для VK API.
    Все клавиатуры создаются как inline=True.
    """

    def __init__(self):
        self.buttons: List[List[Dict[str, Any]]] = []

    def clear(self) -> None:
        """Очищает клавиатуру."""
        self.buttons = []

    @property
    def row_count(self) -> int:
        """Количество строк в клавиатуре."""
        return len(self.buttons)

    @property
    def has_free_rows(self) -> bool:
        """Есть ли ещё свободные строки (меньше MAX_KEYBOARD_ROWS)."""
        return len(self.buttons) < MAX_KEYBOARD_ROWS

    # ========== Inline callback-кнопки ==========

    def add_callback_button(
        self,
        text: str,
        payload: Dict[str, Any],
        color: str = "primary"
    ) -> None:
        """
        Добавляет одну inline-кнопку в новый ряд.
        :param text: текст кнопки
        :param payload: словарь с данными (будет сериализован в JSON)
        :param color: цвет (primary, secondary, negative, positive)
        """
        self.buttons.append([
            {
                "action": {
                    "type": "callback",
                    "label": text,
                    "payload": json.dumps(payload, ensure_ascii=False)
                },
                "color": color
            }
        ])

    def add_callback_row(
        self,
        buttons_data: List[Dict[str, Any]],
    ) -> None:
        """
        Добавляет ряд inline-кнопок.
        :param buttons_data: список словарей вида [{"text": "...", "payload": {...}, "color": "..."}, ...]
        """
        row = []
        for btn in buttons_data:
            row.append({
                "action": {
                    "type": "callback",
                    "label": btn["text"],
                    "payload": json.dumps(btn.get("payload", {}), ensure_ascii=False)
                },
                "color": btn.get("color", "primary")
            })
        self.buttons.append(row)

    # ========== Стандартные навигационные кнопки ==========

    def add_back_button(self, payload: Optional[Dict[str, Any]] = None) -> None:
        """Добавляет кнопку «← Назад»."""
        self.add_callback_button(
            text="← Назад",
            payload=payload or {"cmd": "back"},
            color="secondary"
        )

    def add_main_menu_button(self, payload: Optional[Dict[str, Any]] = None) -> None:
        """Добавляет кнопку «🏠 Главное меню»."""
        self.add_callback_button(
            text="🏠 Главное меню",
            payload=payload or {"cmd": "main_menu"},
            color="secondary"
        )

    def add_confirm_buttons(
        self,
        action: str,
        data: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Добавляет ряд с кнопками подтверждения «✅ Да» / «❌ Нет».
        :param action: имя действия для payload
        :param data: дополнительные данные для payload
        """
        payload_data = data or {}
        self.add_callback_row([
            {
                "text": "✅ Да",
                "payload": {"cmd": "confirm", "action": action, **payload_data},
                "color": "positive"
            },
            {
                "text": "❌ Нет",
                "payload": {"cmd": "cancel", "action": action, **payload_data},
                "color": "negative"
            }
        ])

    def add_document_request_button(
        self,
        action: str,
        data: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Добавляет кнопку для запроса загрузки документа.
        Продавец нажимает, бот ожидает attachment.
        """
        payload_data = data or {}
        self.add_callback_button(
            text="📎 Прикрепить документ",
            payload={"cmd": "attach_document", "action": action, **payload_data},
            color="primary"
        )

    # ========== Пагинация ==========

    def add_pagination_row(
        self,
        base_payload: Dict[str, Any],
        current_page: int,
        total_pages: int,
        page_param: str = "page",
    ) -> None:
        """
        Добавляет строку навигации по страницам: «◀ 1/5 ▶».
        :param base_payload: базовый payload для кнопок (без cmd и page)
        :param current_page: текущая страница (0-based)
        :param total_pages: всего страниц
        :param page_param: имя параметра страницы в payload
        """
        row = []
        # Кнопка «◀ Назад»
        if current_page > 0:
            prev_payload = {**base_payload, "cmd": "paginate", page_param: current_page - 1}
            row.append({
                "action": {
                    "type": "callback",
                    "label": "◀",
                    "payload": json.dumps(prev_payload, ensure_ascii=False)
                },
                "color": "secondary"
            })

        # Индикатор страницы (не кнопка — просто текст)
        if total_pages > 0:
            row.append({
                "action": {
                    "type": "callback",
                    "label": f"{current_page + 1}/{total_pages}",
                    "payload": json.dumps({**base_payload, "cmd": "paginate", page_param: current_page}, ensure_ascii=False)
                },
                "color": "secondary"
            })

        # Кнопка «▶ Вперёд»
        if current_page < total_pages - 1:
            next_payload = {**base_payload, "cmd": "paginate", page_param: current_page + 1}
            row.append({
                "action": {
                    "type": "callback",
                    "label": "▶",
                    "payload": json.dumps(next_payload, ensure_ascii=False)
                },
                "color": "secondary"
            })

        self.buttons.append(row)

    # ========== Сериализация ==========

    def get_keyboard(self) -> Dict[str, Any]:
        """
        Возвращает объект клавиатуры для передачи в VK API.
        Всегда возвращает словарь (для inline-клавиатуры).
        """
        return {
            "inline": True,
            "buttons": self.buttons
        }

    def to_json(self) -> str:
        """Возвращает JSON-строку для VK API (для отладки)."""
        return json.dumps(self.get_keyboard(), ensure_ascii=False)


# =====================================================================
# УТИЛИТЫ ДЛЯ ПАГИНАЦИИ
# =====================================================================

def build_paginated_keyboard(
    items: list,
    item_to_button: Callable[[Any], Dict[str, Any]],
    base_payload: Dict[str, Any],
    current_page: int = 0,
    items_per_page: int = ITEMS_PER_PAGE,
    back_payload: Optional[Dict[str, Any]] = None,
    main_menu: bool = True,
) -> Tuple[str, int, Dict[str, Any]]:
    """
    Строит клавиатуру с пагинацией для списка элементов.

    :param items: полный список элементов
    :param item_to_button: функция, преобразующая элемент в словарь кнопки
                          ({"text": ..., "payload": ..., "color": ...})
    :param base_payload: базовый payload для кнопок пагинации
    :param current_page: текущая страница (0-based)
    :param items_per_page: элементов на странице (макс. 9)
    :param back_payload: payload для кнопки "Назад"
    :param main_menu: добавлять ли кнопку "Главное меню"
    :return: (текст счётчика, всего страниц, словарь клавиатуры VK API)
    """
    total_items = len(items)
    total_pages = max(1, (total_items + items_per_page - 1) // items_per_page)

    # Индексный срез для текущей страницы
    start = current_page * items_per_page
    end = start + items_per_page
    page_items = items[start:end]

    kb = VKKeyboard()
    for item in page_items:
        btn = item_to_button(item)
        kb.add_callback_button(
            text=btn["text"],
            payload=btn.get("payload", {}),
            color=btn.get("color", "primary"),
        )

    # Строка навигации по страницам
    if total_pages > 1:
        kb.add_pagination_row(
            base_payload=base_payload,
            current_page=current_page,
            total_pages=total_pages,
        )

    # Кнопки Назад и Главное меню
    kb.add_back_button(back_payload or {"cmd": "back"})
    if main_menu:
        kb.add_main_menu_button()

    page_label = f" (стр. {current_page + 1}/{total_pages})" if total_pages > 1 else ""
    return page_label, total_pages, kb.get_keyboard()