"""HTTP adapter sang testgen Docker runner (TestcaseGenerator, hợp đồng v1.1).

Không tự viết sandbox: chấm bài luôn đi qua dịch vụ testgen
(`/v1/judge/languages` và `/v1/judge/evaluate`).
"""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Awaitable, Callable, Sequence
from typing import TYPE_CHECKING, cast

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ktoxz.adapters.http_retry import with_retries
from ktoxz.errors import JudgePayloadTooLarge, JudgeRequestError, JudgeUnavailable
from ktoxz.logging_setup import get_logger
from ktoxz.ports import JsonDict, JudgeTest

if TYPE_CHECKING:
    from ktoxz.config import Settings

log = get_logger(__name__)

VALID_VERDICTS: frozenset[str] = frozenset({"AC", "WA", "RE", "TLE", "CE", "MLE", "OLE"})
INFRA_VERDICT = "INFRA"
CLIENT_ERROR_STATUSES: frozenset[int] = frozenset({400, 413, 422})

AsyncSleep = Callable[[float], Awaitable[None]]


class JudgeClientSettings(BaseModel):
    """Tham số vận hành cho `TestgenJudgeClient`, kiểm bằng Pydantic (C1, A7)."""

    model_config = ConfigDict(frozen=True)

    languages_timeout_seconds: float = Field(default=10.0, gt=0.0, allow_inf_nan=False)
    languages_attempts: int = Field(default=3, ge=1)
    connect_timeout_seconds: float = Field(default=10.0, gt=0.0, allow_inf_nan=False)
    evaluate_min_timeout_seconds: float = Field(default=900.0, gt=0.0, allow_inf_nan=False)
    evaluate_base_timeout_seconds: float = Field(default=120.0, ge=0.0, allow_inf_nan=False)
    evaluate_per_test_overhead_seconds: float = Field(default=75.0, ge=0.0, allow_inf_nan=False)
    busy_max_attempts: int = Field(default=30, ge=1)
    busy_max_wait_seconds: float = Field(default=300.0, ge=0.0, allow_inf_nan=False)
    retry_after_default_seconds: float = Field(default=2.0, gt=0.0, allow_inf_nan=False)
    max_test_bytes: int = Field(default=16 * 1024 * 1024, ge=1)
    max_request_bytes: int = Field(default=64 * 1024 * 1024, ge=1)

    @classmethod
    def from_settings(cls, settings: Settings) -> JudgeClientSettings:
        """Tạo cấu hình adapter từ `Settings` của ứng dụng."""
        return cls(
            languages_timeout_seconds=settings.judge_languages_timeout_seconds,
            languages_attempts=settings.judge_languages_attempts,
            connect_timeout_seconds=settings.judge_connect_timeout_seconds,
            evaluate_min_timeout_seconds=settings.judge_evaluate_min_timeout_seconds,
            evaluate_base_timeout_seconds=settings.judge_evaluate_base_timeout_seconds,
            evaluate_per_test_overhead_seconds=settings.judge_evaluate_per_test_overhead_seconds,
            busy_max_attempts=settings.judge_busy_max_attempts,
            busy_max_wait_seconds=settings.judge_busy_max_wait_seconds,
            retry_after_default_seconds=settings.judge_retry_after_default_seconds,
            max_test_bytes=settings.judge_max_test_bytes,
            max_request_bytes=settings.judge_max_request_bytes,
        )

    def evaluate_timeout_seconds(self, test_count: int, time_limit_ms: int) -> float:
        """Tính timeout cho `/v1/judge/evaluate` theo số test và giới hạn thời gian."""
        return evaluate_timeout_seconds(
            test_count,
            time_limit_ms,
            min_timeout_seconds=self.evaluate_min_timeout_seconds,
            base_timeout_seconds=self.evaluate_base_timeout_seconds,
            per_test_overhead_seconds=self.evaluate_per_test_overhead_seconds,
        )


def evaluate_timeout_seconds(
    test_count: int,
    time_limit_ms: int,
    *,
    min_timeout_seconds: float = 900.0,
    base_timeout_seconds: float = 120.0,
    per_test_overhead_seconds: float = 75.0,
) -> float:
    """Chấm cả bộ có thể lâu (build Docker, SSH): nới theo số test và giới hạn thời gian."""
    return max(
        min_timeout_seconds,
        base_timeout_seconds + test_count * (time_limit_ms / 1000.0 + per_test_overhead_seconds),
    )


def _parse_retry_after(raw: str | None, default_seconds: float) -> float:
    """Đọc số giây chờ từ header `Retry-After`; thiếu hoặc hỏng thì dùng mặc định."""
    if raw is None:
        return default_seconds
    stripped = raw.strip()
    if not stripped:
        return default_seconds
    try:
        seconds = float(stripped)
    except ValueError:
        return default_seconds
    if not math.isfinite(seconds) or seconds <= 0:
        return default_seconds
    return seconds


def _raise_for_status(response: httpx.Response) -> None:
    """Đổi mã lỗi HTTP thành exception riêng của repo: 400/413/422 tách khỏi lỗi hạ tầng."""
    status = response.status_code
    if status < 400:
        return
    snippet = response.text[:256]
    if status == 413:
        raise JudgePayloadTooLarge(
            f"Testcase service từ chối payload quá lớn (HTTP 413): {snippet}", status_code=413
        )
    if status in CLIENT_ERROR_STATUSES:
        raise JudgeRequestError(f"Yêu cầu chấm không hợp lệ (HTTP {status}): {snippet}", status_code=status)
    raise JudgeUnavailable(f"Testcase service {status}: {snippet}")


def _parse_json(response: httpx.Response) -> object:
    try:
        data: object = response.json()
        return data
    except ValueError as e:
        raise JudgeUnavailable("Testcase service trả JSON không hợp lệ") from e


def _validate_result_row(
    row: object, expected_ids: frozenset[str], seen_ids: set[str]
) -> tuple[str, JsonDict]:
    """Kiểm một bản ghi kết quả per-test theo hợp đồng v1.1 (tương thích ngược legacy)."""
    if not isinstance(row, dict):
        raise JudgeUnavailable("Bản ghi kết quả per-test không phải đối tượng JSON")
    row_id = row.get("id")
    if not isinstance(row_id, str) or row_id not in expected_ids or row_id in seen_ids:
        raise JudgeUnavailable(f"Testcase id trong kết quả không hợp lệ hoặc trùng lặp: {row_id!r}")
    verdict = row.get("verdict")
    if verdict == INFRA_VERDICT:
        raise JudgeUnavailable("Testcase service báo lỗi hạ tầng (INFRA)")
    if not isinstance(verdict, str) or verdict not in VALID_VERDICTS:
        raise JudgeUnavailable(f"Verdict per-test không hợp lệ: {verdict!r}")
    if not isinstance(row.get("stdout"), str) or not isinstance(row.get("stderr"), str):
        raise JudgeUnavailable("Trường stdout/stderr per-test không phải chuỗi")
    elapsed = row.get("elapsedMs")
    if (
        isinstance(elapsed, bool)
        or not isinstance(elapsed, (int, float))
        or not math.isfinite(elapsed)
        or elapsed < 0
    ):
        raise JudgeUnavailable("Trường elapsedMs per-test không hợp lệ")
    memory_kb = row.get("memoryKb")
    if memory_kb is not None and (
        isinstance(memory_kb, bool) or not isinstance(memory_kb, int) or memory_kb < 0
    ):
        raise JudgeUnavailable("Trường memoryKb per-test không hợp lệ")
    seen_ids.add(row_id)
    return row_id, row


def _validate_results(raw_results: object, tests: Sequence[JudgeTest]) -> list[JsonDict]:
    """Kiểm toàn bộ danh sách `results` và sắp lại đúng thứ tự `tests` đã gửi."""
    if not isinstance(raw_results, list) or len(raw_results) != len(tests):
        raise JudgeUnavailable("Testcase service trả thiếu hoặc thừa kết quả per-test")
    expected_ids = frozenset(t.id for t in tests)
    seen_ids: set[str] = set()
    by_id: dict[str, JsonDict] = {}
    for row in raw_results:
        row_id, validated = _validate_result_row(row, expected_ids, seen_ids)
        by_id[row_id] = validated
    return [by_id[t.id] for t in tests]


class TestgenJudgeClient:
    """Cài `JudgeGateway` qua HTTP theo hợp đồng testgen v1.1.

    Args:
        base_url: Gốc API TestcaseGenerator.
        api_key: Khóa `X-API-Key`; rỗng thì không gửi.
        client: httpx client dùng chung (test truyền client giả).
        config: Tham số timeout, giới hạn kích thước và chờ 503; mặc định lấy chuẩn v1.1.
        sleep: Hàm ngủ bất đồng bộ tiêm vào để test không ngủ thật (T3).
    """

    __test__ = False

    def __init__(
        self,
        base_url: str,
        api_key: str,
        client: httpx.AsyncClient | None = None,
        *,
        config: JudgeClientSettings | None = None,
        sleep: AsyncSleep = asyncio.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._config = config or JudgeClientSettings()
        self._sleep = sleep
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(
                self._config.evaluate_min_timeout_seconds,
                connect=self._config.connect_timeout_seconds,
            )
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def _encode_evaluate_body(
        self,
        *,
        language: str,
        source: str,
        time_limit_ms: int,
        memory_limit_mb: int,
        checker_type: str,
        tests: Sequence[JudgeTest],
    ) -> bytes:
        """Kiểm giới hạn kích thước mỗi test và toàn request trước khi gửi HTTP."""
        if not tests:
            raise JudgeRequestError("Danh sách testcase gửi đi chấm không được rỗng")
        seen_ids: set[str] = set()
        for test in tests:
            if test.id in seen_ids:
                raise JudgeRequestError(f"Danh sách testcase bị trùng id: {test.id!r}")
            seen_ids.add(test.id)
            test_bytes = len(test.input_text.encode("utf-8")) + len(test.expected_output.encode("utf-8"))
            if test_bytes > self._config.max_test_bytes:
                raise JudgePayloadTooLarge(
                    f"Testcase {test.id!r} vượt giới hạn kích thước mỗi test "
                    f"({test_bytes} > {self._config.max_test_bytes} bytes)"
                )
        body: JsonDict = {
            "mode": "ONLINE_JUDGE",
            "language": language,
            "source": source,
            "timeLimitMs": time_limit_ms,
            "memoryLimitMb": memory_limit_mb,
            "checkerType": checker_type.upper(),
            "tests": [
                {"id": t.id, "input_text": t.input_text, "expected_output": t.expected_output} for t in tests
            ],
        }
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if len(raw) > self._config.max_request_bytes:
            raise JudgePayloadTooLarge(
                f"Yêu cầu chấm vượt giới hạn kích thước toàn request "
                f"({len(raw)} > {self._config.max_request_bytes} bytes)"
            )
        return raw

    async def _get_json(self, path: str, *, timeout: float, attempts: int) -> object:
        url = f"{self.base_url}{path}"

        async def send() -> httpx.Response:
            return await self._client.request("GET", url, headers=self._headers(), timeout=timeout)

        try:
            response = await with_retries(send, attempts=attempts)
        except httpx.HTTPError as e:
            raise JudgeUnavailable(f"Không kết nối được TestcaseGenerator: {e}") from e
        if response.status_code >= 400:
            raise JudgeUnavailable(f"Testcase service {response.status_code}: {response.text[:256]}")
        return _parse_json(response)

    async def _post_evaluate(self, raw_body: bytes, *, timeout: float) -> object:
        """Gửi `POST /v1/judge/evaluate`; không thử lại lỗi mạng, chỉ chờ lại khi 503 busy."""
        url = f"{self.base_url}/v1/judge/evaluate"
        waited = 0.0
        max_attempts = self._config.busy_max_attempts
        max_wait = self._config.busy_max_wait_seconds

        for attempt in range(1, max_attempts + 1):
            try:
                response = await self._client.request(
                    "POST", url, headers=self._headers(), content=raw_body, timeout=timeout
                )
            except httpx.HTTPError as e:
                raise JudgeUnavailable(f"Không kết nối được TestcaseGenerator: {e}") from e

            if response.status_code != 503:
                _raise_for_status(response)
                return _parse_json(response)

            delay = _parse_retry_after(
                response.headers.get("Retry-After"),
                self._config.retry_after_default_seconds,
            )
            if attempt >= max_attempts:
                raise JudgeUnavailable(
                    f"Testcase service bận (HTTP 503) sau {attempt} lần thử (đã chờ {waited:.1f}s): "
                    f"{response.text[:256]}"
                )
            if waited + delay > max_wait:
                raise JudgeUnavailable(
                    f"Testcase service bận (HTTP 503), chờ thêm {delay:.1f}s sẽ vượt giới hạn "
                    f"{max_wait:.1f}s (đã chờ {waited:.1f}s sau {attempt} lần thử): {response.text[:256]}"
                )
            log.warning(
                "judge_busy_retry",
                attempt=attempt,
                max_attempts=max_attempts,
                wait_seconds=delay,
                waited_seconds=waited,
                max_wait_seconds=max_wait,
            )
            await self._sleep(delay)
            waited += delay

        raise AssertionError("unreachable: busy_max_attempts >= 1")

    async def languages(self) -> list[dict[str, str]]:
        """Danh mục ngôn ngữ `[{id, name}]`.

        Raises:
            JudgeUnavailable: lỗi kết nối hoặc dữ liệu sai cấu trúc.
        """
        rows = await self._get_json(
            "/v1/judge/languages",
            timeout=self._config.languages_timeout_seconds,
            attempts=self._config.languages_attempts,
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
        """Chấm nguyên bộ test theo hợp đồng testgen v1.1 (tương thích ngược CE cũ).

        Không thử lại lỗi mạng: một lần chấm tốn tài nguyên runner, lỗi hạ tầng đánh dấu IE.
        Riêng HTTP 503 chờ theo `Retry-After` trong giới hạn cấu hình rồi thử lại.

        Raises:
            JudgePayloadTooLarge: test hoặc toàn request vượt giới hạn kích thước (chặn trước khi gửi hoặc 413).
            JudgeRequestError: yêu cầu không hợp lệ (400/422 hoặc danh sách test sai).
            JudgeUnavailable: lỗi mạng, timeout, 5xx, 503 hết lượt, `INFRA`, hoặc JSON sai cấu trúc.
        """
        raw_body = self._encode_evaluate_body(
            language=language,
            source=source,
            time_limit_ms=time_limit_ms,
            memory_limit_mb=memory_limit_mb,
            checker_type=checker_type,
            tests=tests,
        )
        timeout = self._config.evaluate_timeout_seconds(len(tests), time_limit_ms)
        payload = await self._post_evaluate(raw_body, timeout=timeout)
        return self._validate(payload, tests)

    @staticmethod
    def _validate(payload: object, tests: Sequence[JudgeTest]) -> JsonDict:
        if not isinstance(payload, dict) or payload.get("mode") != "ONLINE_JUDGE":
            raise JudgeUnavailable("Kết quả Testcase service thiếu mode ONLINE_JUDGE")

        contract_version = payload.get("contractVersion")
        if contract_version is not None and (
            not isinstance(contract_version, str) or not contract_version.strip()
        ):
            raise JudgeUnavailable("Trường contractVersion của Testcase service không hợp lệ")

        compile_error = payload.get("compileError")
        if compile_error is not None and not isinstance(compile_error, str):
            raise JudgeUnavailable("Trường compileError của Testcase service không phải chuỗi")

        top_verdict = payload.get("verdict")
        if top_verdict is not None:
            if top_verdict == INFRA_VERDICT:
                raise JudgeUnavailable("Testcase service báo lỗi hạ tầng (INFRA)")
            if not isinstance(top_verdict, str) or top_verdict not in VALID_VERDICTS:
                raise JudgeUnavailable(f"Verdict tổng của Testcase service không hợp lệ: {top_verdict!r}")

        raw_results = payload.get("results")
        is_legacy_ce = (
            contract_version is None
            and isinstance(compile_error, str)
            and (raw_results is None or raw_results == [])
        )
        if is_legacy_ce:
            if top_verdict is not None and top_verdict != "CE":
                raise JudgeUnavailable("Kết quả Testcase service mâu thuẫn giữa compileError và verdict")
            return payload

        ordered_results = _validate_results(raw_results, tests)
        normalized: JsonDict = {**payload, "results": ordered_results}
        if top_verdict is not None and top_verdict != "CE" and isinstance(compile_error, str):
            if compile_error:
                raise JudgeUnavailable("Kết quả Testcase service có compileError nhưng verdict không phải CE")
            normalized.pop("compileError", None)
        elif top_verdict == "CE" and compile_error is None:
            # Phòng hờ response v1.1 trả verdict CE nhưng thiếu compileError: lấy stderr đầu tiên cho judging.py
            normalized["compileError"] = next(
                (str(row["stderr"]) for row in ordered_results if row["stderr"]), ""
            )
        return normalized
