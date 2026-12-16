import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from oj import approach

REFERENCE = "for i in range(n):\n    print(3 ** i)\nlimit = 37"
STATEMENT = {"vi": {"legend": "Cho số nguyên n.", "input": "Nhập n từ 2 tới 10."}}


@pytest.fixture
def run_hint(monkeypatch):
    chat = Mock()
    trajectory = Mock()
    monkeypatch.setattr(approach.hint, "chat", chat)
    monkeypatch.setattr(approach.hint, "trajectory", trajectory)
    monkeypatch.setattr(approach.scales, "profile", lambda _: {"prerequisite_level": "L3"})
    monkeypatch.setattr(approach.scales, "knowledge", lambda _: {"level": "L2"})

    def run(text, stage=1):
        chat.return_value = json.dumps({"status": "ok", "text": text})
        user = SimpleNamespace(id="test")
        problem = SimpleNamespace(ref_source=REFERENCE, statement=STATEMENT, tags=["math"], rating=1000)
        thread = SimpleNamespace(hint_level=0, messages=[])
        request = SimpleNamespace(hint_request=True, hint_level=stage)
        result = approach.respond(user, problem, thread, request, 0, Mock())
        payload = json.loads(chat.call_args.args[2][1]["content"])
        return result, payload, trajectory.call_args

    return run


@pytest.mark.parametrize(
    "text",
    [
        "Hãy dùng CẤP SỐ NHÂN.",
        "Thu cap so nhan.",
        "Ví dụ 1, 3, 9.",
        "Dùng lũy thừa của 3.",
        "Hãy tính 2^n.",
        "Thử cố định 37.",
        "Xét x * k.",
        "Hãy dùng a[i].",
        "Dùng DFS.",
    ],
)
def test_h1_replaces_leaks(run_hint, text):
    (answer, meta, _), payload, logged = run_hint(text)
    assert answer == approach.H1_FALLBACK
    assert meta["h1_guard"] == "replaced"
    assert meta["h1_guard_reason"] in {"forbidden_term", "formula", "reference_constant"}
    assert "reference" not in payload and "tags" not in payload
    assert logged.args[5] == approach.H1_FALLBACK
    assert REFERENCE not in str(logged.args[4])


@pytest.mark.parametrize(
    "text",
    [
        "Hãy đọc lại ràng buộc của n và thử vài giá trị nhỏ.",
        "Đọc kỹ dữ liệu vào.",
        "Hãy thử n bằng 2.",
        "Tự kiểm tra điều kiện của đề.",
        "Hãy chuyển sang xét các giá trị nhỏ của n.",
        "Thử với n = 1 và n = 2.",
        "Xét khi n ≤ 5.",
    ],
)
def test_h1_keeps_safe_text(run_hint, text):
    (answer, meta, _), payload, _ = run_hint(text)
    assert answer == text
    assert meta["h1_guard"] == "passed"
    assert set(payload) == {"statement", "rating", "knowledge", "prerequisite", "stage", "earlier_approaches"}


@pytest.mark.parametrize("stage", [2, 3])
def test_higher_stages_keep_reference_and_existing_behavior(run_hint, stage):
    (answer, meta, _), payload, _ = run_hint("Xét cấp số nhân.", stage)
    assert payload["reference"] == REFERENCE
    assert payload["tags"] == ["math"]
    assert answer == "Xét cấp số nhân."
    assert "h1_guard" not in meta


def test_h1_limits_safe_response_to_three_sentences(run_hint):
    (answer, _, _), _, _ = run_hint("Đọc đề. Xem dữ liệu vào. Kiểm tra ràng buộc. Thử tay.")
    assert answer == "Đọc đề. Xem dữ liệu vào. Kiểm tra ràng buộc."


def test_h1_replaces_code_rejected_by_protected(run_hint):
    text = "```python\nprint(n)\n```"
    assert not approach.h1_leak(text, REFERENCE, STATEMENT)[0]
    (answer, meta, _), _, _ = run_hint(text)
    assert answer == approach.H1_FALLBACK
    assert meta["h1_guard"] == "replaced"
    assert meta["h1_guard_reason"] == "code"
