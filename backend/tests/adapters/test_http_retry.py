"""Thử lại có giới hạn (không ngủ thật)."""

from __future__ import annotations

import httpx
import pytest

from ktoxz.adapters import http_retry
from ktoxz.adapters.http_retry import with_retries


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_: float) -> None:
        return None

    monkeypatch.setattr(http_retry.asyncio, "sleep", instant)


async def test_succeeds_after_transient_errors() -> None:
    attempts = 0

    async def send() -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200)

    response = await with_retries(send, attempts=3)
    assert response.status_code == 200 and attempts == 3


async def test_gives_up_after_limit() -> None:
    async def send() -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(httpx.ConnectError):
        await with_retries(send, attempts=2)
