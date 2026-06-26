"""
Модель города (City).
Справочник городов для торговых точек.
"""
from datetime import datetime
from typing import TYPE_CHECKING, List

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from botapp.database import Base

if TYPE_CHECKING:
    from botapp.models.point import Point


class City(Base):
    __tablename__ = "cities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(
        String(150), unique=True, nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Отношения
    points: Mapped[List["Point"]] = relationship(back_populates="city")

    def __repr__(self) -> str:
        return f"<City id={self.id} name={self.name}>"