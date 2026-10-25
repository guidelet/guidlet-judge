"""HTTP adapter sang testgen Docker runner (Final_TestcaseGenerator :8000).

Không tự viết sandbox — chấm bài luôn đi qua dịch vụ testgen (giữ hướng
kiến trúc cũ: /v1/judge/languages và /v1/judge/evaluate).
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from ktoxz.config import get_settings

VALID_VERDICTS = {"AC", "WA", "RE", "TLE"}


class JudgeUnavailable(Exception):
    pass


class TestgenJudgeClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        s = get_settings()
        self.base_url = (base_url or s.testgen_api_url).rstrip("/")
        self.api_key = api_key if api_key is not None else s.testgen_api_key
        self._client = client

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=httpx.Timeout(900.0, connect=10.0))
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    async def _request(self, path: str, body: dict | None, timeout: float) -> Any:
        client = self._get_client()
        try:
            response = await client.request(
                "POST" if body else "GET",
                f"{self.base_url}{path}",
                headers=self._headers(),
                json=body,
                timeout=timeout,
            )
        except httpx.HTTPError as e:
            raise JudgeUnavailable(f"Không kết nối được TestcaseGenerator: {e}") from e
        if response.status_code >= 400:
            raise JudgeUnavailable(
                f"Testcase service {response.status_code}: {response.text[:256]}"
            )
        try:
            return response.json()
        except ValueError as e:
            raise JudgeUnavailable("Testcase service trả JSON không hợp lệ") from e

    async def languages(self) -> list[dict[str, str]]:
        rows = await self._request("/v1/judge/languages", None, timeout=10.0)
        if not isinstance(rows, list) or any(
            not isinstance(row, dict)
            or not isinstance(row.get("id"), str)
            or not isinstance(row.get("name"), str)
            for row in rows
        ):
            raise JudgeUnavailable("Catalog ngôn ngữ của Testcase service không hợp lệ")
        return rows

    async def evaluate(
        self,
        *,
        language: str,
        source: str,
        time_limit_ms: int,
        memory_limit_mb: int,
        checker_type: str,
        tests: list[dict],
    ) -> dict:
        """Chấm nguyên bộ test. Trả payload có compileError hoặc results."""
        payload = await self._request(
            "/v1/judge/evaluate",
            {
                "mode": "ONLINE_JUDGE",
                "language": language,
                "source": source,
                "timeLimitMs": time_limit_ms,
                "memoryLimitMb": memory_limit_mb,
                "checkerType": checker_type.upper(),
                "tests": [
                    {
                        "id": t["id"],
                        "input_text": t["input_text"],
                        "expected_output": t["expected_output"],
                    }
                    for t in tests
                ],
            },
            timeout=max(900.0, 120.0 + len(tests) * (time_limit_ms / 1000.0 + 75.0)),
        )
        self._validate(payload, tests)
        return payload

    @staticmethod
    def _validate(payload: Any, tests: list[dict]) -> None:
        if not isinstance(payload, dict) or payload.get("mode") != "ONLINE_JUDGE":
            raise JudgeUnavailable("Kết quả Testcase service thiếu mode ONLINE_JUDGE")
        if isinstance(payload.get("compileError"), str):
            return
        results = payload.get("results")
        if not isinstance(results, list) or len(results) != len(tests):
            raise JudgeUnavailable("Testcase service trả thiếu kết quả per-test")
        for row, test in zip(results, tests):
            if (
                not isinstance(row, dict)
                or row.get("id") != test["id"]
                or row.get("verdict") not in VALID_VERDICTS
                or not isinstance(row.get("stdout"), str)
                or not isinstance(row.get("stderr"), str)
                or not isinstance(row.get("elapsedMs"), (int, float))
                or row["elapsedMs"] < 0
            ):
                raise JudgeUnavailable("Bản ghi kết quả per-test không hợp lệ")


_client: TestgenJudgeClient | None = None


def get_judge_client() -> TestgenJudgeClient:
    global _client
    if _client is None:
        _client = TestgenJudgeClient()
    return _client


async def wait_for_judge(max_seconds: float = 0.0) -> bool:
    """Dùng trong test/ops: đợi Testcase API sẵn sàng (nếu cần)."""
    deadline = asyncio.get_event_loop().time() + max_seconds
    while True:
        try:
            await get_judge_client().languages()
            return True
        except JudgeUnavailable:
            if asyncio.get_event_loop().time() >= deadline:
                return False
            await asyncio.sleep(1.0)
