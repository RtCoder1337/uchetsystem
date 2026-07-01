# command_registry.py
from typing import List, Callable, Awaitable, Optional

class CommandMeta:
    def __init__(self, name: str, description: str, handler: Callable[..., Awaitable], permission: Optional[str] = None):
        self.name = name
        self.description = description
        self.handler = handler
        self.permission = permission   # None – доступно всем

# Глобальный реестр
COMMANDS: List[CommandMeta] = []

def register_command(name: str, description: str, permission: Optional[str] = None):
    """Декоратор для регистрации команды с указанием права (permission) или None для публичных команд."""
    def decorator(handler):
        COMMANDS.append(CommandMeta(name, description, handler, permission))
        return handler
    return decorator