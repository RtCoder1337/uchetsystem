"""
Модель торговой точки (Point).
Связана с городом (City) и пользователем (User).
assigned_user_id может быть NULL — точка не назначена.
"""
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base

if TYPE_CHECKING:
    from ..models.city import City
    from ..models.user import User
    from ..models.supervisor_assignment import SupervisorAssignment
    from ..models.shift import SalesShift
    from ..models.user_assignment import UserAssignment


class Point(Base):
    __tablename__ = "points"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True,
        comment="Уникальный код точки"
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    address: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    city_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("cities.id"), nullable=False, index=True
    )
    assigned_user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True,
        comment="Привязанный продавец (может быть NULL)"
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Отношения
    city: Mapped["City"] = relationship(back_populates="points")
    assigned_user: Mapped[Optional["User"]] = relationship(
        back_populates="assigned_points", foreign_keys=[assigned_user_id]
    )
    point_assignments: Mapped[List["UserAssignment"]] = relationship(
        back_populates="point", cascade="all, delete-orphan"
    )
    supervisor_assignments: Mapped[List["SupervisorAssignment"]] = relationship(
        back_populates="point"
    )
    shifts: Mapped[List["SalesShift"]] = relationship(back_populates="point")

    def __repr__(self) -> str:
        return f"<Point id={self.id} code={self.code} name={self.name}>"