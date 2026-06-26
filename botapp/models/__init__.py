"""
Модели данных для VK бота управления торговыми точками.
Таблицы соответствуют PDF-спецификации:
- Users, Cities, Points, SupervisorAssignments, SalesShifts, ShiftDocuments
"""
from botapp.models.user import User
from botapp.models.city import City
from botapp.models.point import Point
from botapp.models.supervisor_assignment import SupervisorAssignment
from botapp.models.shift import SalesShift, ShiftDocument

__all__ = [
    "User",
    "City",
    "Point",
    "SupervisorAssignment",
    "SalesShift",
    "ShiftDocument",
]