"""Adapter đọc TestcaseGenerator (fake transport, không gọi mạng)."""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

from ktoxz.adapters.testgen_http import TestgenClient
from ktoxz.errors import TestgenUnavailable


def _client(handle: Callable[[httpx.Request], httpx.Response]) -> TestgenClient:
    transport = httpx.MockTransport(handle)
    return TestgenClient("http://testgen.test", "", client=httpx.AsyncClient(transport=transport))


async def test_not_found_maps_to_none() -> None:
    client = _client(lambda request: httpx.Response(404))
    assert await client.get_generation_job("x") is None
    assert await client.list_generation_jobs() == []


async def test_server_error_raises_repo_error() -> None:
    client = _client(lambda request: httpx.Response(500, text="boom"))
    with pytest.raises(TestgenUnavailable):
        await client.get_certified_suite("c1")


async def test_wrong_shape_raises() -> None:
    client = _client(lambda request: httpx.Response(200, json={"not": "a list"}))
    with pytest.raises(TestgenUnavailable):
        await client.list_chats()
