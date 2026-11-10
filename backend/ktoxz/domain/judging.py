"""Tổng hợp kết quả chấm từng test thành verdict và điểm của submission."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ScoredTest:
    """Kết quả một test sau khi tính điểm."""

    testcase_id: str
    ordinal: int
    verdict: str
    elapsed_ms: int
    stdout_preview: str
    stderr_preview: str
    points_awarded: int


@dataclass(frozen=True)
class TestSpec:
    """Thông tin testcase cần cho việc tính điểm."""

    __test__ = False

    id: str
    ordinal: int
    points: int


@dataclass(frozen=True)
class JudgeOutcome:
    verdict: str
    score: int
    max_score: int
    compile_output: str | None
    tests: tuple[ScoredTest, ...]


PREVIEW_CHARS = 2048
COMPILE_OUTPUT_CHARS = 8192


# Any: payload JSON của runner, đã được adapter testgen_judge kiểm cấu trúc trước khi tới đây.
def score_submission(tests: Sequence[TestSpec], payload: Mapping[str, Any]) -> JudgeOutcome:
    """Tính verdict và điểm từ payload chấm đã được adapter kiểm cấu trúc.

    Verdict tổng là verdict khác AC đầu tiên theo thứ tự test; lỗi biên dịch cho CE.
    Mỗi test AC được trọn điểm của test đó.

    Args:
        tests: Testcase theo đúng thứ tự đã gửi đi chấm.
        payload: Kết quả có `compileError` (chuỗi) hoặc `results` (cùng độ dài `tests`).

    Returns:
        Kết quả tổng hợp.
    """
    max_score = sum(t.points for t in tests)
    compile_error = payload.get("compileError")
    if isinstance(compile_error, str):
        return JudgeOutcome(
            verdict="CE",
            score=0,
            max_score=max_score,
            compile_output=compile_error[:COMPILE_OUTPUT_CHARS] or None,
            tests=(),
        )
    overall = "AC"
    score = 0
    scored: list[ScoredTest] = []
    for test, result in zip(tests, payload["results"], strict=True):
        verdict = str(result["verdict"])
        if overall == "AC" and verdict != "AC":
            overall = verdict
        awarded = test.points if verdict == "AC" else 0
        score += awarded
        scored.append(
            ScoredTest(
                testcase_id=test.id,
                ordinal=test.ordinal,
                verdict=verdict,
                elapsed_ms=int(result["elapsedMs"]),
                stdout_preview=(result.get("stdout") or "")[:PREVIEW_CHARS],
                stderr_preview=(result.get("stderr") or "")[:PREVIEW_CHARS],
                points_awarded=awarded,
            )
        )
    return JudgeOutcome(
        verdict=overall, score=score, max_score=max_score, compile_output=None, tests=tuple(scored)
    )
