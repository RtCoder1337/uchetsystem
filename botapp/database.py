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
        
        # Миграция: меняем тип vk_id с Integer на VARCHAR(50) если нужно
        await _migrate_vk_id_to_string(conn)
        
        # Создаём триггер для NOTIFY при изменении ролей пользователей
        await _create_user_role_trigger(conn)
        
    logger.info("Database tables created successfully")


async def _create_user_role_trigger(conn) -> None:
    """
    Создаёт триггер на таблице users для отправки NOTIFY при INSERT/UPDATE/DELETE.
    Это позволяет боту актуализировать Redis-кэш при любых изменениях в БД
    (включая прямые SQL-запросы, не только через бота).
    """
    # Функция триггера
    await conn.execute(text("""
        CREATE OR REPLACE FUNCTION notify_user_role_change() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                PERFORM pg_notify('user_role_changes', 
                    json_build_object('action', 'delete', 'vk_id', OLD.vk_id)::text);
                RETURN OLD;
            ELSIF TG_OP = 'UPDATE' AND (OLD.role IS DISTINCT FROM NEW.role OR OLD.vk_id IS DISTINCT FROM NEW.vk_id) THEN
                -- Если изменился vk_id — удаляем старый ключ
                IF OLD.vk_id IS DISTINCT FROM NEW.vk_id THEN
                    PERFORM pg_notify('user_role_changes', 
                        json_build_object('action', 'delete', 'vk_id', OLD.vk_id)::text);
                END IF;
                -- Записываем новый
                PERFORM pg_notify('user_role_changes', 
                    json_build_object('action', 'update', 'vk_id', NEW.vk_id, 'role', NEW.role)::text);
                RETURN NEW;
            ELSIF TG_OP = 'INSERT' THEN
                PERFORM pg_notify('user_role_changes', 
                    json_build_object('action', 'insert', 'vk_id', NEW.vk_id, 'role', NEW.role)::text);
                RETURN NEW;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """))
    
    # Триггер (пересоздаём, если существует)
    await conn.execute(text("DROP TRIGGER IF EXISTS users_role_change_trigger ON users;"))
    await conn.execute(text("""
        CREATE TRIGGER users_role_change_trigger
        AFTER INSERT OR UPDATE OR DELETE ON users
        FOR EACH ROW EXECUTE FUNCTION notify_user_role_change();
    """))
    
    logger.info("User role change trigger created (LISTEN/NOTIFY)")


async def _migrate_vk_id_to_string(conn) -> None:
    """
    Миграция колонки users.vk_id с Integer на VARCHAR(50).
    VK ID может быть числом или строкой (короткая ссылка).
    """
    from sqlalchemy import text
    
    # Проверяем текущий тип колонки
    result = await conn.execute(text(
        "SELECT data_type FROM information_schema.columns "
        "WHERE table_name = 'users' AND column_name = 'vk_id'"
    ))
    row = result.fetchone()
    
    if row and row[0] == 'integer':
        logger.info("Migrating users.vk_id from integer to varchar(50)...")
        await conn.execute(text(
            "ALTER TABLE users ALTER COLUMN vk_id TYPE VARCHAR(50) USING vk_id::VARCHAR"
        ))
        logger.info("Migration completed: users.vk_id is now VARCHAR(50)")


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