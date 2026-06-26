"""
Связующая таблица для связи многие-ко-многим (Supervisor <-> Point).
Позволяет одному супервайзеру обслуживать несколько точек,
а одной точке — быть привязанной к нескольким супервайзерам.
"""
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from botapp.database import Base

if TYPE_CHECKING:
    from botapp.models.user import User
    from botapp.models.point import Point


class SupervisorAssignment(Base):
    __tablename__ = "supervisor_assignments"
    __table_args__ = (
        UniqueConstraint("supervisor_id", "point_id", name="uq_supervisor_point"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    supervisor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True
    )
    point_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("points.id"), nullable=False, index=True
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Отношения
    supervisor: Mapped["User"] = relationship(
        back_populates="supervisor_assignments",
        foreign_keys=[supervisor_id],
    )
    point: Mapped["Point"] = relationship(back_populates="supervisor_assignments")

    def __repr__(self) -> str:
        return f"<SupervisorAssignment supervisor={self.supervisor_id} point={self.point_id}>"