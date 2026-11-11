"""HTTP adapter sang testgen Docker runner (TestcaseGenerator).

Không tự viết sandbox: chấm bài luôn đi qua dịch vụ testgen
(`/v1/judge/languages` và `/v1/judge/evaluate`).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import cast

import httpx

from ktoxz.adapters.http_retry import with_retries
from ktoxz.errors import JudgeUnavailable
from ktoxz.ports import JsonDict, JudgeTest

VALID_VERDICTS = {"AC", "WA", "RE", "TLE"}
LANGUAGES_TIMEOUT_SECONDS = 10.0
LANGUAGES_ATTEMPTS = 3


def evaluate_timeout_seconds(test_count: int, time_limit_ms: int) -> float:
    """Chấm cả bộ có thể lâu (build Docker, SSH): nới theo số test và giới hạn thời gian."""
    return max(900.0, 120.0 + test_count * (time_limit_ms / 1000.0 + 75.0))


class TestgenJudgeClient:
    """Cài `JudgeGateway` qua HTTP.

    Args:
        base_url: Gốc API TestcaseGenerator.
        api_key: Khóa `X-API-Key`; rỗng thì không gửi.
        client: httpx client dùng chung (test truyền client giả).
    """

    __test__ = False

    def __init__(self, base_url: str, api_key: str, client: httpx.AsyncClient | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(900.0, connect=10.0))

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    async def _request(self, path: str, body: JsonDict | None, timeout: float, attempts: int) -> object:
        url = f"{self.base_url}{path}"

        async def send() -> httpx.Response:
            return await self._client.request(
                "POST" if body else "GET", url, headers=self._headers(), json=body, timeout=timeout
            )

        try:
            response = await with_retries(send, attempts=attempts)
        except httpx.HTTPError as e:
            raise JudgeUnavailable(f"Không kết nối được TestcaseGenerator: {e}") from e
        if response.status_code >= 400:
            raise JudgeUnavailable(f"Testcase service {response.status_code}: {response.text[:256]}")
        try:
            data: object = response.json()
            return data
        except ValueError as e:
            raise JudgeUnavailable("Testcase service trả JSON không hợp lệ") from e

    async def languages(self) -> list[dict[str, str]]:
        """Danh mục ngôn ngữ `[{id, name}]`.

        Raises:
            JudgeUnavailable: lỗi kết nối hoặc dữ liệu sai cấu trúc.
        """
        rows = await self._request(
            "/v1/judge/languages", None, timeout=LANGUAGES_TIMEOUT_SECONDS, attempts=LANGUAGES_ATTEMPTS
        )
        if not isinstance(rows, list) or any(
            not isinstance(row, dict)
            or not isinstance(row.get("id"), str)
            or not isinstance(row.get("name"), str)
            for row in rows
        ):
            raise JudgeUnavailable("Catalog ngôn ngữ của Testcase service không hợp lệ")
        return cast(list[dict[str, str]], rows)

    async def evaluate(
        self,
        *,
        language: str,
        source: str,
        time_limit_ms: int,
        memory_limit_mb: int,
        checker_type: str,
        tests: Sequence[JudgeTest],
    ) -> JsonDict:
        """Chấm nguyên bộ test. Trả payload có `compileError` hoặc `results` đã kiểm.

        Không thử lại: một lần chấm tốn tài nguyên runner, lỗi thì job được đánh dấu IE.

        Raises:
            JudgeUnavailable: lỗi kết nối hoặc kết quả sai cấu trúc.
        """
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
                    {"id": t.id, "input_text": t.input_text, "expected_output": t.expected_output}
                    for t in tests
                ],
            },
            timeout=evaluate_timeout_seconds(len(tests), time_limit_ms),
            attempts=1,
        )
        return self._validate(payload, tests)

    @staticmethod
    def _validate(payload: object, tests: Sequence[JudgeTest]) -> JsonDict:
        if not isinstance(payload, dict) or payload.get("mode") != "ONLINE_JUDGE":
            raise JudgeUnavailable("Kết quả Testcase service thiếu mode ONLINE_JUDGE")
        if isinstance(payload.get("compileError"), str):
            return payload
        results = payload.get("results")
        if not isinstance(results, list) or len(results) != len(tests):
            raise JudgeUnavailable("Testcase service trả thiếu kết quả per-test")
        for row, test in zip(results, tests, strict=True):
            if (
                not isinstance(row, dict)
                or row.get("id") != test.id
                or row.get("verdict") not in VALID_VERDICTS
                or not isinstance(row.get("stdout"), str)
                or not isinstance(row.get("stderr"), str)
                or not isinstance(row.get("elapsedMs"), (int, float))
                or row["elapsedMs"] < 0
            ):
                raise JudgeUnavailable("Bản ghi kết quả per-test không hợp lệ")
        return payload
