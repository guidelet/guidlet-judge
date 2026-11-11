"""Adapter SQLAlchemy async: sở hữu engine và session factory của một tiến trình."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


class Database:
    """Kết nối Postgres dùng chung trong một tiến trình (API hoặc worker).

    Args:
        url: DSN SQLAlchemy async, ví dụ `postgresql+asyncpg://...`.
    """

    def __init__(self, url: str) -> None:
        self._engine: AsyncEngine = create_async_engine(
            url, pool_size=10, max_overflow=10, pool_pre_ping=True
        )
        self._session_factory = async_sessionmaker(self._engine, expire_on_commit=False, autoflush=False)

    @property
    def engine(self) -> AsyncEngine:
        return self._engine

    def session(self) -> AsyncSession:
        """Mở session mới; người gọi tự commit (dùng cho request API)."""
        return self._session_factory()

    @asynccontextmanager
    async def session_scope(self) -> AsyncIterator[AsyncSession]:
        """Phạm vi giao dịch: commit khi thoát bình thường, rollback rồi ném lại khi lỗi."""
        async with self._session_factory() as session:
            try:
                yield session
                await session.commit()
            except BaseException:
                # rollback cả khi task bị hủy để không để lại giao dịch treo trong pool
                await session.rollback()
                raise

    async def dispose(self) -> None:
        await self._engine.dispose()
