"""
Модели смены (SalesShift) и документа смены (ShiftDocument).
Жизненный цикл смены:
  open -> closed (с обязательной загрузкой документа)
"""
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..database import Base
from ..config import config

if TYPE_CHECKING:
    from ..models.user import User
    from ..models.point import Point


class SalesShift(Base):
    __tablename__ = "sales_shifts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    point_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("points.id"), nullable=False, index=True
    )
    user_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=config.SHIFT_STATUS_OPEN,
        index=True,
        comment="open | closed",
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    closed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    start_balance: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00"),
        comment="Начальный баланс в кассе"
    )
    expected_balance: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True,
        comment="Ожидаемый баланс (рассчитывается системой)"
    )
    real_balance: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True,
        comment="Реальный баланс (вводит продавец/супервайзер)"
    )
    variance: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True,
        comment="Вариация: real_balance - expected_balance"
    )
    total_sales: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True, default=Decimal("0.00"),
        comment="Сумма продаж за смену"
    )
    total_returns: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True, default=Decimal("0.00"),
        comment="Сумма возвратов за смену"
    )
    proceeds_cash: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True, default=Decimal("0.00"),
        comment="Наличная выручка (из МойСклад)"
    )
    proceeds_no_cash: Mapped[Optional[Decimal]] = mapped_column(
        Numeric(12, 2), nullable=True, default=Decimal("0.00"),
        comment="Безналичная выручка (из МойСклад)"
    )
    moysklad_shift_id: Mapped[Optional[str]] = mapped_column(
        String(255), nullable=True, index=True,
        comment="Внешний ID смены из МойСклад"
    )
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Отношения
    point: Mapped["Point"] = relationship(back_populates="shifts")
    user: Mapped[Optional["User"]] = relationship(back_populates="shifts")
    documents: Mapped[List["ShiftDocument"]] = relationship(
        back_populates="shift", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<SalesShift id={self.id} point={self.point_id} status={self.status}>"


class ShiftAction(Base):
    """
    Журнал действий со сменами.
    Фиксирует операции открытия/закрытия с привязкой к пользователю и точке.
    Дата берётся автоматически (текущее серверное время).
    """
    __tablename__ = "shift_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shift_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales_shifts.id"), nullable=False, index=True
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True,
        comment="Кто выполнил действие"
    )
    point_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("points.id"), nullable=False, index=True,
        comment="На какой точке"
    )
    action: Mapped[str] = mapped_column(
        String(20), nullable=False,
        comment="open | close"
    )
    action_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        comment="Время действия (текущее серверное)"
    )
    note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Отношения
    shift: Mapped["SalesShift"] = relationship()
    user: Mapped["User"] = relationship()

    def __repr__(self) -> str:
        return f"<ShiftAction id={self.id} shift={self.shift_id} action={self.action}>"


class ShiftDocument(Base):
    __tablename__ = "shift_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shift_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sales_shifts.id"), nullable=False, index=True
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # Отношения
    shift: Mapped["SalesShift"] = relationship(back_populates="documents")

    def __repr__(self) -> str:
        return f"<ShiftDocument id={self.id} shift={self.shift_id} file={self.file_name}>"