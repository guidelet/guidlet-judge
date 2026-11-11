"""FastAPI dependency: lấy phụ thuộc từ container gắn trên `app.state`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, cast

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from ktoxz.container import AppContainer


def get_container(request: Request) -> AppContainer:
    return cast("AppContainer", request.app.state.container)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    """Session cho một request; router tự commit."""
    async with get_container(request).database.session() as session:
        yield session
