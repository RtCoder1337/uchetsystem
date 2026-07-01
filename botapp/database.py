"""
Подключение к PostgreSQL через SQLAlchemy 2.0 (async).
Реализует Row-Level Security (RLS) на уровне БД.
"""
import logging
import re
from typing import AsyncGenerator, Optional

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy import text
from sqlalchemy.orm import DeclarativeBase

from .config import config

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

RLS_POLICIES = [
    """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies 
        WHERE schemaname = 'public' 
        AND tablename = 'points' 
        AND policyname = 'supervisor_points_policy'
    ) THEN
        CREATE POLICY supervisor_points_policy ON points
            FOR SELECT TO public
            USING (
                current_setting('app.current_role') = 'supervisor'
                AND id IN (
                    SELECT point_id FROM supervisor_assignments
                    WHERE supervisor_id = current_setting('app.current_user_id')::int
                )
            );
    END IF;
END $$;
    """,
    """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies 
        WHERE schemaname = 'public' 
        AND tablename = 'sales_shifts' 
        AND policyname = 'supervisor_shifts_policy'
    ) THEN
        CREATE POLICY supervisor_shifts_policy ON sales_shifts
            FOR ALL TO public
            USING (
                current_setting('app.current_role') = 'supervisor'
                AND point_id IN (
                    SELECT point_id FROM supervisor_assignments
                    WHERE supervisor_id = current_setting('app.current_user_id')::int
                )
            );
    END IF;
END $$;
    """,
    """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies 
        WHERE schemaname = 'public' 
        AND tablename = 'points' 
        AND policyname = 'seller_points_policy'
    ) THEN
        CREATE POLICY seller_points_policy ON points
            FOR SELECT TO public
            USING (
                current_setting('app.current_role') = 'seller'
                AND assigned_user_id = current_setting('app.current_user_id')::int
            );
    END IF;
END $$;
    """,
    """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_policies 
        WHERE schemaname = 'public' 
        AND tablename = 'sales_shifts' 
        AND policyname = 'seller_shifts_policy'
    ) THEN
        CREATE POLICY seller_shifts_policy ON sales_shifts
            FOR ALL TO public
            USING (
                current_setting('app.current_role') = 'seller'
                AND user_id = current_setting('app.current_user_id')::int
            );
    END IF;
END $$;
    """
]
async def setup_rls():
    async with engine.begin() as conn:
        # Включаем RLS на таблицах
        #await conn.execute(text("ALTER TABLE points ENABLE ROW LEVEL SECURITY;"))
        #await conn.execute(text("ALTER TABLE sales_shifts ENABLE ROW LEVEL SECURITY;"))
        
        # Выполняем каждый блок политик
        for policy_sql in RLS_POLICIES:
            if policy_sql.strip():
                await conn.execute(text(policy_sql))
        logger.info("RLS policies applied successfully")