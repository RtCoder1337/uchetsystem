"""
VK Bot Application
Архитектура: Event-Driven с асинхронной обработкой внутри
Принцип: синхронность на границе (VK API), асинхронность внутри (обработка сообщений)

Фасад пакета — единая точка входа для всех импортов.
Все модули импортируют друг друга через этот пакет, что исключает циклические зависимости.
"""

# Импорт модулей в правильном порядке (сначала независимые, затем зависимые)
from . import config
from . import utils
from . import command_registry
from . import vk_keyboard
from . import database
from . import models
from . import auth
from . import dispatcher
from . import session
from . import services
from . import handlers

# Реэкспорт ключевых компонентов для удобства
from .config import config as app_config
from .dispatcher import Event, Dispatcher, dispatcher as app_dispatcher
from .database import (
    Base,
    engine,
    async_session_factory,
    get_session,
    init_db,
    dispose_db,
    setup_rls,
)
from .auth import RBAC, get_or_create_user, get_user_by_vk_id, set_user_role, is_admin, check_user_role
from .utils import sanitize_text, extract_command, is_idempotent_key, AsyncRetry
from .command_registry import CommandMeta, COMMANDS, register_command
from .vk_keyboard import VKKeyboard
from .session import session_manager, SessionState