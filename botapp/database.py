"""
Подключение к PostgreSQL через SQLAlchemy 2.0 (async).
Реализует Row-Level Security (RLS) на уровне БД.
"""
import logging
from typing import AsyncGenerator, Optional

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy import text
from sqlalchemy.orm import DeclarativeBase

from botapp.config import config

logger = logging.getLogger(__name__)

# Асинхронный engine
engine = create_async_engine(
    config.DATABASE_URL,
    echo=False,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
)

# Фабрика сессий
async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    """Базовый класс для всех моделей SQLAlchemy."""
    pass


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Асинхронный генератор сессии (для FastAPI/ContextManager)."""
    async with async_session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """Создаёт все таблицы в БД (первоначальная инициализация)."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("Database tables created successfully")


async def dispose_db():
    """Закрывает соединение с БД."""
    await engine.dispose()
    logger.info("Database connection closed")


# --- Row-Level Security (RLS) ---

RLS_POLICIES = """
-- Политика для Супервайзера: видит только свои точки
CREATE POLICY IF NOT EXISTS supervisor_points_policy ON points
    FOR SELECT TO public
    USING (
        current_setting('app.current_role') = 'supervisor'
        AND id IN (
            SELECT point_id FROM supervisor_assignments
            WHERE supervisor_id = current_setting('app.current_user_id')::int
        )
    );

-- Политика для Супервайзера: видит смены своих точек
CREATE POLICY IF NOT EXISTS supervisor_shifts_policy ON sales_shifts
    FOR ALL TO public
    USING (
        current_setting('app.current_role') = 'supervisor'
        AND point_id IN (
            SELECT point_id FROM supervisor_assignments
            WHERE supervisor_id = current_setting('app.current_user_id')::int
        )
    );

-- Политика для Продавца: видит только свою точку
CREATE POLICY IF NOT EXISTS seller_points_policy ON points
    FOR SELECT TO public
    USING (
        current_setting('app.current_role') = 'seller'
        AND assigned_user_id = current_setting('app.current_user_id')::int
    );

-- Политика для Продавца: видит только свои смены
CREATE POLICY IF NOT EXISTS seller_shifts_policy ON sales_shifts
    FOR ALL TO public
    USING (
        current_setting('app.current_role') = 'seller'
        AND user_id = current_setting('app.current_user_id')::int
    );
"""


async def setup_rls():
    """Настраивает RLS политики в PostgreSQL."""
    async with engine.begin() as conn:
        # Включаем RLS на таблицах
        for table in ["points", "sales_shifts", "supervisor_assignments"]:
            await conn.execute(
                text(f"ALTER TABLE IF EXISTS {table} ENABLE ROW LEVEL SECURITY;")
            )
        # Применяем политики
        await conn.execute(text(RLS_POLICIES))
    logger.info("RLS policies applied")
