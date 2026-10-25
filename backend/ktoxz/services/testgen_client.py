"""Client Testcase API cho product integration (F5) và tool của assistant."""

from __future__ import annotations

from typing import Any

import httpx

from ktoxz.config import get_settings


class TestgenClient:
    """Read-only client: list/get generation jobs, certified suite, chats."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        s = get_settings()
        self.base_url = (base_url or s.testgen_api_url).rstrip("/")
        self.api_key = api_key if api_key is not None else s.testgen_api_key
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0))

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"accept": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    async def _get(self, path: str) -> Any:
        response = await self._client.get(
            f"{self.base_url}{path}", headers=self._headers()
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    async def list_generation_jobs(self, limit: int = 20) -> list[dict]:
        return await self._get(f"/v1/generation-jobs?limit={max(1, min(limit, 100))}")

    async def get_generation_job(self, job_id: str) -> dict | None:
        return await self._get(f"/v1/generation-jobs/{job_id}")

    async def get_certified_suite(self, chat_id: str) -> dict | None:
        return await self._get(f"/v1/chats/{chat_id}/suite")

    async def list_chats(self, limit: int = 20) -> list[dict]:
        return await self._get(f"/v1/chats?limit={max(1, min(limit, 100))}")


_client: TestgenClient | None = None


def get_testgen_client() -> TestgenClient:
    global _client
    if _client is None:
        _client = TestgenClient()
    return _client
