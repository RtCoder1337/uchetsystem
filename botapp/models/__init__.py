"""
Модели данных для VK бота управления торговыми точками.
Таблицы соответствуют PDF-спецификации:
- Users, Cities, Points, SupervisorAssignments, SalesShifts, ShiftDocuments
"""
from .user import User
from .city import City
from .point import Point
from .supervisor_assignment import SupervisorAssignment
from .user_assignment import UserAssignment
from .shift import SalesShift, ShiftAction, ShiftDocument

__all__ = [
    "User",
    "City",
    "Point",
    "SupervisorAssignment",
    "UserAssignment",
    "SalesShift",
    "ShiftAction",
    "ShiftDocument",
]
