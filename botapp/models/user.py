"""
Модель пользователя (User).
Роли: admin, supervisor, seller.
"""
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import DateTime, Enum, Integer, String, Boolean, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base
from ..config import config

if TYPE_CHECKING:
    from ..models.point import Point
    from ..models.supervisor_assignment import SupervisorAssignment
    from ..models.shift import SalesShift
    from ..models.user_assignment import UserAssignment


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vk_id: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    username: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    role: Mapped[str] = mapped_column(
        Enum(
            config.ROLE_ADMIN,
            config.ROLE_SUPERVISOR,
            config.ROLE_SELLER,
            name="user_role",
        ),
        nullable=False,
        default=config.ROLE_SELLER,
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # Отношения
    supervisor_assignments: Mapped[List["SupervisorAssignment"]] = relationship(
        back_populates="supervisor", foreign_keys="SupervisorAssignment.supervisor_id"
    )
    assigned_points: Mapped[List["Point"]] = relationship(
        back_populates="assigned_user", foreign_keys="Point.assigned_user_id"
    )
    point_assignments: Mapped[List["UserAssignment"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    shifts: Mapped[List["SalesShift"]] = relationship(back_populates="user")

    def __repr__(self) -> str:
        return f"<User id={self.id} vk_id={self.vk_id} role={self.role}>"