"""Client đọc API TestcaseGenerator cho product integration và tool của assistant."""

from __future__ import annotations

from typing import Any

import httpx

from ktoxz.adapters.http_retry import with_retries
from ktoxz.errors import TestgenUnavailable
from ktoxz.ports import JsonDict

GET_ATTEMPTS = 3


class TestgenClient:
    """Cài `TestgenGateway`: chỉ đọc generation jobs, certified suite, chats.

    Args:
        base_url: Gốc API TestcaseGenerator.
        api_key: Khóa `X-API-Key`; rỗng thì không gửi.
        client: httpx client (test truyền client giả).
    """

    __test__ = False

    def __init__(self, base_url: str, api_key: str, client: httpx.AsyncClient | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0))

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"accept": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    async def _get(self, path: str) -> Any:
        url = f"{self.base_url}{path}"

        async def send() -> httpx.Response:
            return await self._client.get(url, headers=self._headers())

        try:
            response = await with_retries(send, attempts=GET_ATTEMPTS)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise TestgenUnavailable(f"TestcaseGenerator lỗi: {e}") from e

    async def _get_list(self, path: str) -> list[JsonDict]:
        data = await self._get(path)
        if data is None:
            return []
        if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
            raise TestgenUnavailable(f"TestcaseGenerator trả danh sách sai cấu trúc ở {path}")
        return data

    async def _get_object(self, path: str) -> JsonDict | None:
        data = await self._get(path)
        if data is None:
            return None
        if not isinstance(data, dict):
            raise TestgenUnavailable(f"TestcaseGenerator trả object sai cấu trúc ở {path}")
        return data

    async def list_generation_jobs(self, limit: int = 20) -> list[JsonDict]:
        return await self._get_list(f"/v1/generation-jobs?limit={max(1, min(limit, 100))}")

    async def get_generation_job(self, job_id: str) -> JsonDict | None:
        return await self._get_object(f"/v1/generation-jobs/{job_id}")

    async def get_certified_suite(self, chat_id: str) -> JsonDict | None:
        return await self._get_object(f"/v1/chats/{chat_id}/suite")

    async def list_chats(self, limit: int = 20) -> list[JsonDict]:
        return await self._get_list(f"/v1/chats?limit={max(1, min(limit, 100))}")
