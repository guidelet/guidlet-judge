from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from oj import hint


BASE_EVIDENCE = "[E1] sample 1: AC\n\n[S] latest submission: WA, passed 3/4 tests\n"
MODEL = "m2-hint-sealion-27b"
CODE = "print('student source')"
QUALITY = {
    "B1": {"level": 2, "evidence": [{"line": 9, "end": 11, "note": "hàm đang làm nhiều việc"}]},
    "B2": {"level": 3, "evidence": [{"line": 7, "note": "không đưa vào gợi ý"}]},
    "B3": {"level": 1, "evidence": [{"line": 8, "note": "thân khối không thụt lề"}]},
}
QUALITY_BLOCK = (
    "[Q] automatic code-quality estimate (may be wrong; style only, not correctness)\n"
    "[Q1] B3 presentation: level 1 (systemic problems) · line 8: thân khối không thụt lề\n"
    "[Q2] B1 structure: level 2 (local problems) · lines 9-11: hàm đang làm nhiều việc"
)


@pytest.fixture
def generate(monkeypatch):
    monkeypatch.setattr(hint, "current", lambda: MODEL)
    monkeypatch.setattr(hint, "controller_status", lambda: {MODEL: {"ready": True}})
    monkeypatch.setattr(hint, "evidence", lambda *a, **kw: ("WA", BASE_EVIDENCE))
    fill = Mock(wraps=hint.fill)
    monkeypatch.setattr(hint, "fill", fill)
    monkeypatch.setattr(
        hint,
        "chat",
        Mock(
            side_effect=[
                '{"status":"ok","issue_id":"boundary","relevant_region":"line 5"}',
                '{"status":"ok","hint":"Hãy kiểm tra điều kiện biên."}',
            ]
        ),
    )
    user = SimpleNamespace(id="student", consent_training=False)
    problem = SimpleNamespace(
        id="test",
        title_vi="Bài mẫu",
        title_en="",
        statement={},
        samples=[],
        time_limit_ms=1000,
        memory_limit_mb=256,
    )

    def run(quality, *, explicit=True, code=CODE, submitted_code=CODE):
        stored = SimpleNamespace(quality=quality, source=submitted_code)
        if explicit:
            submission = stored
        else:
            submission = None
            latest = Mock(return_value=stored)
            monkeypatch.setattr(hint, "_latest_submission", latest)
            session_factory = Mock()
            session_factory.return_value.__enter__ = Mock()
            session_factory.return_value.__exit__ = Mock()
            monkeypatch.setattr(hint.db, "SessionLocal", session_factory)
        text, meta = hint.generate(user, problem, code, "python3", 1, Mock(), submission=submission)
        assert text == "Hãy kiểm tra điều kiện biên."
        if not explicit:
            assert latest.call_args.args[1:] == ("student", "test")
        payloads = {call.args[0]: call.kwargs for call in fill.call_args_list}
        assert payloads["diagnose_user.txt"]["evidence_or_null"].encode() == BASE_EVIDENCE.encode()
        assert payloads["hint_user.txt"]["level"] == "L1"
        assert (
            payloads["hint_user.txt"]["issue_id_and_relevant_region_without_a_repair"] == "boundary: line 5"
        )
        return payloads["hint_user.txt"]["evidence_or_null"], meta

    return run


@pytest.mark.parametrize("flag", [None, "0"])
def test_flag_off_keeps_original_evidence_bytes(monkeypatch, generate, flag):
    if flag is None:
        monkeypatch.delenv("OJ_M3_QUALITY_CONTEXT", raising=False)
    else:
        monkeypatch.setenv("OJ_M3_QUALITY_CONTEXT", flag)
    ev, meta = generate(QUALITY, submitted_code="print('old code')")
    assert ev.encode() == BASE_EVIDENCE.encode()
    assert (meta["quality_context"], meta["quality_items"]) == (False, 0)
    assert "quality_skipped" not in meta


@pytest.mark.parametrize("explicit", [True, False])
def test_context_is_appended_only_to_hint_prompt(monkeypatch, generate, explicit):
    monkeypatch.setenv("OJ_M3_QUALITY_CONTEXT", "1")
    ev, meta = generate(QUALITY, explicit=explicit)
    assert ev == BASE_EVIDENCE + "\n\n" + QUALITY_BLOCK
    assert CODE not in ev
    assert (meta["quality_context"], meta["quality_items"]) == (True, 2)
    assert "thân khối không thụt lề" not in str(meta)


def test_manual_hint_matches_after_normalizing_trailing_whitespace(monkeypatch, generate):
    monkeypatch.setenv("OJ_M3_QUALITY_CONTEXT", "1")
    ev, meta = generate(
        QUALITY, explicit=False, code=f"{CODE}\nprint(2)", submitted_code=f"{CODE}  \r\nprint(2)\t\r\n  \r\n"
    )
    assert ev == BASE_EVIDENCE + "\n\n" + QUALITY_BLOCK
    assert meta["quality_context"] is True


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("editor_code", ["print('edited')", f"\n{CODE}", f"    {CODE}"])
def test_changed_code_skips_quality_without_changing_evidence(monkeypatch, generate, explicit, editor_code):
    monkeypatch.setenv("OJ_M3_QUALITY_CONTEXT", "1")
    ev, meta = generate(QUALITY, explicit=explicit, code=editor_code)
    assert ev.encode() == BASE_EVIDENCE.encode()
    assert (meta["quality_context"], meta["quality_items"], meta["quality_skipped"]) == (
        False,
        0,
        "code_changed",
    )


@pytest.mark.parametrize("quality", [None, {"B1": {"level": 4}, "B2": {"level": 3}}])
def test_no_context_when_quality_missing_or_already_meets_rubric(monkeypatch, generate, quality):
    monkeypatch.setenv("OJ_M3_QUALITY_CONTEXT", "1")
    ev, meta = generate(quality)
    assert ev.encode() == BASE_EVIDENCE.encode()
    assert (meta["quality_context"], meta["quality_items"]) == (False, 0)


def test_caps_context_at_six_single_line_notes():
    entries = [{"line": 1, "note": "multiple\nlines"}] + [
        {"line": line, "note": "ghi chú trình bày"} for line in range(2, 10)
    ]
    items = hint.quality_items({"B3": {"level": 1, "evidence": entries}})
    assert [line for _, line, _, _ in items] == list(range(2, 8))
