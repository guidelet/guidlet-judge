"""Tổng hợp verdict/điểm từ kết quả chấm."""

from __future__ import annotations

import pytest

from ktoxz.domain.judging import TestSpec, score_submission

TESTS = [TestSpec("t1", 1, 2), TestSpec("t2", 2, 3), TestSpec("t3", 3, 5)]


def _result(test_id: str, verdict: str) -> dict[str, object]:
    return {"id": test_id, "verdict": verdict, "stdout": "o" * 3000, "stderr": "", "elapsedMs": 7.9}


def test_all_ac_gets_full_score() -> None:
    outcome = score_submission(TESTS, {"results": [_result(t.id, "AC") for t in TESTS]})
    assert outcome.verdict == "AC"
    assert (outcome.score, outcome.max_score) == (10, 10)
    assert [t.points_awarded for t in outcome.tests] == [2, 3, 5]
    assert outcome.tests[0].elapsed_ms == 7
    assert len(outcome.tests[0].stdout_preview) == 2048


def test_first_non_ac_verdict_wins() -> None:
    payload = {"results": [_result("t1", "AC"), _result("t2", "TLE"), _result("t3", "WA")]}
    outcome = score_submission(TESTS, payload)
    assert outcome.verdict == "TLE"
    assert outcome.score == 2


def test_compile_error_scores_zero() -> None:
    outcome = score_submission(TESTS, {"compileError": "SyntaxError"})
    assert outcome.verdict == "CE"
    assert outcome.score == 0 and outcome.max_score == 10
    assert outcome.compile_output == "SyntaxError"
    assert outcome.tests == ()


def test_result_count_mismatch_raises() -> None:
    with pytest.raises(ValueError):
        score_submission(TESTS, {"results": [_result("t1", "AC")]})
