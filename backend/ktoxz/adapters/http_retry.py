"""Gọi HTTP có số lần thử lại giới hạn cho lỗi tạm thời (E4)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx

RETRYABLE = (httpx.TimeoutException, httpx.TransportError)


async def with_retries(
    send: Callable[[], Awaitable[httpx.Response]],
    *,
    attempts: int,
    backoff_seconds: float = 0.5,
) -> httpx.Response:
    """Gọi `send` tối đa `attempts` lần khi gặp lỗi mạng tạm thời.

    Raises:
        httpx.TimeoutException | httpx.TransportError: lỗi của lần thử cuối.
    """
    for attempt in range(1, attempts + 1):
        try:
            return await send()
        except RETRYABLE:
            if attempt == attempts:
                raise
            await asyncio.sleep(backoff_seconds * attempt)
    raise AssertionError("unreachable: attempts >= 1")
