"""Smoke thật đối với dịch vụ TestcaseGenerator v1.1 (không chạy trong CI mặc định, T4).

Chạy thủ công với env đã đặt (`KTOXZ_TESTGEN_API_URL`, `KTOXZ_TESTGEN_API_KEY`):
    uv run pytest -m integration tests/adapters/test_testgen_judge_smoke.py -v -s
"""

from __future__ import annotations

import os
import time

import pytest

from ktoxz.adapters.testgen_judge import TestgenJudgeClient
from ktoxz.domain.judging import TestSpec, score_submission
from ktoxz.ports import JudgeTest


def _smoke_client() -> TestgenJudgeClient:
    url = os.environ.get("KTOXZ_TESTGEN_API_URL", "").strip()
    api_key = os.environ.get("KTOXZ_TESTGEN_API_KEY", "").strip()
    if not url or not api_key:
        pytest.skip("Cần đặt KTOXZ_TESTGEN_API_URL và KTOXZ_TESTGEN_API_KEY để chạy smoke test")
    return TestgenJudgeClient(url, api_key)


@pytest.mark.integration
async def test_smoke_evaluate_ac_and_ce() -> None:
    client = _smoke_client()
    try:
        langs = await client.languages()
        lang_ids = {row["id"] for row in langs}
        language = "python3" if "python3" in lang_ids else "cpp20"
        ac_source = (
            "a, b = map(int, input().split())\nprint(a + b)\n"
            if language == "python3"
            else "#include <iostream>\nint main(){long long a,b;std::cin>>a>>b;std::cout<<a+b<<'\\n';}\n"
        )
        ce_source = "def broken(:\n    pass\n" if language == "python3" else "int main( { return 0;\n"
        tests = [JudgeTest("t1", "1 2\n", "3\n"), JudgeTest("t2", "10 25\n", "35\n")]
        specs = [TestSpec("t1", 1, 5), TestSpec("t2", 2, 5)]

        t0 = time.monotonic()
        ac_payload = await client.evaluate(
            language=language,
            source=ac_source,
            time_limit_ms=2000,
            memory_limit_mb=256,
            checker_type="token",
            tests=tests,
        )
        ac_elapsed = time.monotonic() - t0
        ac_outcome = score_submission(specs, ac_payload)
        assert ac_payload.get("contractVersion") == "1.1"
        assert ac_outcome.verdict == "AC"
        assert ac_outcome.score == 10

        t1 = time.monotonic()
        ce_payload = await client.evaluate(
            language=language,
            source=ce_source,
            time_limit_ms=2000,
            memory_limit_mb=256,
            checker_type="token",
            tests=tests,
        )
        ce_elapsed = time.monotonic() - t1
        ce_outcome = score_submission(specs, ce_payload)
        assert ce_payload.get("contractVersion") == "1.1"
        assert ce_outcome.verdict == "CE"
        assert ce_outcome.compile_output

        print(
            f"\nSMOKE OK: lang={language} "
            f"AC(contractVersion={ac_payload.get('contractVersion')}, verdict={ac_outcome.verdict}, "
            f"time={ac_elapsed:.2f}s) "
            f"CE(contractVersion={ce_payload.get('contractVersion')}, verdict={ce_outcome.verdict}, "
            f"compile_output_len={len(ce_outcome.compile_output)}, time={ce_elapsed:.2f}s)"
        )
    finally:
        await client.aclose()
