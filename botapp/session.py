"""
Управление сессиями пользователей VK бота.
Хранит состояние навигации (текущее меню, выбранные объекты, ожидающие подтверждения).
In-memory хранилище (для MVP). Может быть заменено на Redis в будущем.
"""

import logging
from typing import Optional, Dict, Any, List
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class SessionState:
    """Состояние сессии пользователя."""

    # Стек навигации (история меню для кнопки «Назад»)
    menu_stack: List[str] = field(default_factory=list)

    # Выбранные объекты
    selected_city_id: Optional[int] = None
    selected_point_id: Optional[int] = None
    selected_shift_id: Optional[int] = None

    # Ожидающее подтверждение
    pending_action: Optional[str] = None
    pending_data: Dict[str, Any] = field(default_factory=dict)

    # Ожидание загрузки документа
    awaiting_document: bool = False
    document_action: Optional[str] = None
    document_data: Dict[str, Any] = field(default_factory=dict)

    # Флаг: ожидает ли бот текстовый ввод (не команду)
    awaiting_text_input: bool = False
    text_input_action: Optional[str] = None

    # Режим чата: ID пользователя (супервайзера), которому отправляются сообщения
    chat_with_user_id: Optional[str] = None

    # Режим добавления пользователя: данные для создания
    pending_add_user_data: Dict[str, Any] = field(default_factory=dict)

    # Активна ли inline-клавиатура (если да — можно редактировать сообщение)
    last_message_id: Optional[int] = None
    last_peer_id: Optional[int] = None

    def current_menu(self) -> Optional[str]:
        """Возвращает текущее меню (верх стека)."""
        return self.menu_stack[-1] if self.menu_stack else None

    def push_menu(self, menu_name: str) -> None:
        """Переход в новое меню."""
        self.menu_stack.append(menu_name)

    def pop_menu(self) -> Optional[str]:
        """Возврат в предыдущее меню. Возвращает новое текущее меню или None."""
        if self.menu_stack:
            self.menu_stack.pop()
        return self.current_menu()

    def clear_navigation(self) -> None:
        """Полный сброс навигации (кнопка «Главное меню»)."""
        self.menu_stack.clear()
        self.selected_city_id = None
        self.selected_point_id = None
        self.selected_shift_id = None
        self.chat_with_user_id = None

    def clear_pending(self) -> None:
        """Сброс ожидающих действий."""
        self.pending_action = None
        self.pending_data = {}
        self.awaiting_document = False
        self.document_action = None
        self.document_data = {}
        self.awaiting_text_input = False
        self.text_input_action = None
        self.chat_with_user_id = None
        self.pending_add_user_data = {}


class SessionManager:
    """
    Менеджер сессий пользователей.
    Хранит состояние в памяти: {user_id: SessionState}
    """

    def __init__(self):
        self._sessions: Dict[int, SessionState] = {}

    def get_session(self, user_id: int) -> SessionState:
        """Возвращает сессию пользователя (создаёт, если нет)."""
        if user_id not in self._sessions:
            self._sessions[user_id] = SessionState()
            logger.debug("Created new session for user %d", user_id)
        return self._sessions[user_id]

    def clear_session(self, user_id: int) -> None:
        """Удаляет сессию пользователя."""
        if user_id in self._sessions:
            del self._sessions[user_id]
            logger.debug("Cleared session for user %d", user_id)

    def has_session(self, user_id: int) -> bool:
        """Проверяет, есть ли активная сессия."""
        return user_id in self._sessions

    def reset_navigation(self, user_id: int) -> None:
        """Сбрасывает навигацию пользователя."""
        session = self.get_session(user_id)
        session.clear_navigation()
        session.clear_pending()

    def set_pending_action(
        self,
        user_id: int,
        action: str,
        data: Optional[Dict[str, Any]] = None
    ) -> None:
        """Устанавливает ожидающее подтверждение действия."""
        session = self.get_session(user_id)
        session.pending_action = action
        session.pending_data = data or {}

    def set_awaiting_document(
        self,
        user_id: int,
        action: str,
        data: Optional[Dict[str, Any]] = None
    ) -> None:
        """Устанавливает режим ожидания загрузки документа."""
        session = self.get_session(user_id)
        session.awaiting_document = True
        session.document_action = action
        session.document_data = data or {}

    def set_awaiting_text(
        self,
        user_id: int,
        action: Optional[str]
    ) -> None:
        """Устанавливает режим ожидания текстового ввода.
        Если action is None — сбрасывает режим ожидания."""
        session = self.get_session(user_id)
        if action is None:
            session.awaiting_text_input = False
            session.text_input_action = None
        else:
            session.awaiting_text_input = True
            session.text_input_action = action

    def update_last_message(
        self,
        user_id: int,
        message_id: int,
        peer_id: int
    ) -> None:
        """Сохраняет ID последнего сообщения (для редактирования)."""
        session = self.get_session(user_id)
        session.last_message_id = message_id
        session.last_peer_id = peer_id

    def start_chat(self, user_id: int, target_user_id: str) -> None:
        """Начинает режим чата с пользователем."""
        session = self.get_session(user_id)
        session.chat_with_user_id = target_user_id

    def end_chat(self, user_id: int) -> None:
        """Завершает режим чата."""
        session = self.get_session(user_id)
        session.chat_with_user_id = None

    def get_chat_target(self, user_id: int) -> Optional[str]:
        """Возвращает ID пользователя, с которым идёт чат."""
        session = self.get_session(user_id)
        return session.chat_with_user_id


# Глобальный экземпляр менеджера сессий
session_manager = SessionManager()
