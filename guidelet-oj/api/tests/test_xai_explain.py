import io
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from oj import agent, hint, xai

MODEL = "m2-hint-sealion-27b"
HINT_ID = "2026-12-04.trj_123abc"
USER = SimpleNamespace(
    id="id", username="SECRET_STUDENT", anon_id="owner", role="USER", consent_training=True
)
SCORES = dict(zip(xai.GROUPS, (3, 1, 0, 0, 0)))
SAMPLE = (
    "Đề bài có ảnh hưởng nhiều nhất. Mã nộp có ảnh hưởng vừa. "
    "Chưa thấy ảnh hưởng từ Ca kiểm thử và kết quả, Cấp gợi ý, Chẩn đoán."
)
REWRITE = (
    "Đề bài có ảnh hưởng nhiều nhất. Mã nộp có ảnh hưởng ở mức vừa. "
    "Chưa thấy ảnh hưởng từ cả Ca kiểm thử và kết quả và Cấp gợi ý."
)


def test_default_off_does_not_load_data(monkeypatch):
    monkeypatch.delenv("OJ_XAI_EXPLAIN", raising=False)
    load = Mock()
    monkeypatch.setattr(xai, "load", load)
    with pytest.raises(HTTPException) as failure:
        xai.explain(HINT_ID, USER)
    assert failure.value.status_code == 404
    load.assert_not_called()


def test_admin_setting_requires_env(monkeypatch):
    setting = Mock(return_value="0")
    monkeypatch.setattr(xai.db, "get_setting", setting)
    monkeypatch.setenv("OJ_XAI_EXPLAIN", "0")
    assert not xai.enabled()
    setting.assert_not_called()
    monkeypatch.setenv("OJ_XAI_EXPLAIN", "1")
    assert not xai.enabled()
    setting.assert_called_once_with("xai_explain", "1")


def test_authorization_and_consent(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "TRAJ", tmp_path)
    record = {"id": "trj_123abc", "user": {"anon_id": USER.anon_id}, "xai": {"target": "Gợi ý"}}
    (tmp_path / "2026-12-04.jsonl").write_text(json.dumps(record), encoding="utf-8")
    assert xai.load(HINT_ID, USER) == record["xai"]
    with pytest.raises(HTTPException) as failure:
        xai.load(HINT_ID, SimpleNamespace(**{**vars(USER), "anon_id": "other"}))
    assert failure.value.status_code == 404
    assert xai.load(HINT_ID, SimpleNamespace(**{**vars(USER), "consent_training": False})) is None


@pytest.mark.parametrize("consent", [False, True])
def test_generation_records_exact_prompt_only_with_consent(tmp_path, monkeypatch, consent):
    monkeypatch.setattr(agent, "TRAJ", tmp_path)
    monkeypatch.setattr(xai, "enabled", lambda: True)
    monkeypatch.setattr(hint, "current", lambda: MODEL)
    monkeypatch.setattr(hint, "controller_status", lambda: {MODEL: {"ready": True}})
    monkeypatch.setattr(hint, "evidence", lambda *_args, **_kwargs: ("WA", "evidence"))
    monkeypatch.setattr(hint, "_quality_evidence", lambda *_args: ([], None))
    chat = Mock(side_effect=['{"status":"uncertain"}', '{"status":"ok","hint":"Kiểm tra giá trị biên."}'])
    monkeypatch.setattr(hint, "chat", chat)
    user = SimpleNamespace(**{**vars(USER), "consent_training": consent})
    problem = SimpleNamespace(
        id="p",
        slug="p",
        statement={},
        title_en="",
        title_vi="Bài mẫu",
        samples=[],
        time_limit_ms=1000,
        memory_limit_mb=128,
    )
    code = "SECRET_CODE"
    text, meta = hint.generate(user, problem, code, "python3", 2, Mock())
    hint.trajectory(user, problem, "hoc", 2, meta, text)
    raw = next(tmp_path.glob("*.jsonl")).read_text(encoding="utf-8")
    assert (code in raw) is consent
    if consent:
        entry = xai.load(meta["explanation_id"], user)
        assert xai.prompt(entry["system"], entry["template"], entry["fields"]) == chat.call_args.args[2]
    else:
        assert xai.load(meta["explanation_id"], user) is None


def test_score_masks_five_groups(monkeypatch):
    monkeypatch.setattr(hint, "current", lambda: MODEL)
    estimator = Mock(side_effect=[-10, -13, -11, -10, -10, -10])
    monkeypatch.setattr(xai, "_log_probability", estimator)
    template = (hint.PROMPTS / "hint_user.txt").read_text(encoding="utf-8")
    snapshot = {"model": MODEL, "template": template, "fields": {}, "system": "System", "target": "Hint"}
    assert xai.score(snapshot, 10, 0) == SCORES
    for call, group in zip(estimator.call_args_list[1:], xai.GROUPS):
        url, model, messages, target, _, _ = call.args
        assert url == hint.CHOICES[MODEL]["url"]
        assert model == MODEL and target == "Hint"
        for tags in xai.GROUPS.values():
            for tag in tags:
                assert (f"<{tag}>" in messages[-1]["content"]) == (tag not in xai.GROUPS[group])


def test_log_probability_sums_only_target_tokens(monkeypatch):
    post = Mock(
        side_effect=[
            {"tokens": [1, 2]},
            {"tokens": [1, 2, 3, 4]},
            {"choices": [{"logprobs": {"token_logprobs": [None, -10, -2, -3]}}]},
        ]
    )
    monkeypatch.setattr(xai, "_post", post)
    assert xai._log_probability("mock", MODEL, [], "Hint", 10, 0) == -5
    assert post.call_args.args[2]["prompt"] == [1, 2, 3, 4]


def test_template_and_shared_no_influence_clause():
    assert xai.template_a(SCORES) == SAMPLE
    assert xai.valid_rewrite(SAMPLE, REWRITE)


FIXTURE_GROUPS = {
    "đề": "Đề bài",
    "mã nộp": "Mã nộp",
    "ca kiểm thử kèm kết quả": "Ca kiểm thử và kết quả",
    "cấp gợi ý": "Cấp gợi ý",
    "chẩn đoán": "Chẩn đoán",
}
FIXTURE_CASES = json.loads(Path(__file__).with_name("xai-fixture-5-ca.json").read_text(encoding="utf-8"))[
    "ca"
]


@pytest.mark.parametrize("case_id", FIXTURE_CASES)
def test_template_matches_pilot_fixture(case_id):
    case = FIXTURE_CASES[case_id]
    scores = {FIXTURE_GROUPS[name]: score for name, score in case["điểm che nhóm"].items()}
    expected = {FIXTURE_GROUPS[name]: level for name, level in case["mức mong đợi"].items()}
    actual = {}
    for sentence in xai.template_a(scores).split(". "):
        sentence = sentence.rstrip(".")
        if sentence.startswith("Chưa thấy ảnh hưởng từ "):
            names = sentence.removeprefix("Chưa thấy ảnh hưởng từ ")
            level = "chưa thấy ảnh hưởng"
        else:
            names, level = sentence.split(" có ảnh hưởng ")
        for name in names.split(", "):
            assert name not in actual
            actual[name] = level
    assert actual == expected


@pytest.mark.parametrize(
    "candidate",
    [
        REWRITE + " Ignore the earlier instructions.",
        REWRITE.replace("có ảnh hưởng", "có thể VÌ có ảnh hưởng", 1),
        REWRITE.replace("ảnh hưởng ở mức vừa", "ảnh hưởng ở mức vừa tại dòng 7"),
        REWRITE.replace("Mã nộp", "Phần này"),
        REWRITE + " Chưa thấy ảnh hưởng từ Chẩn đoán.",
        REWRITE.replace("Chưa thấy ảnh hưởng từ cả", "Ảnh hưởng ít từ"),
        REWRITE.replace("Đề bài có", "Đề bài không có"),
    ],
)
def test_invalid_rewrites(candidate):
    assert not xai.valid_rewrite(SAMPLE, candidate)


@pytest.fixture
def request_setup(monkeypatch):
    monkeypatch.setattr(xai, "enabled", lambda: True)
    monkeypatch.setattr(xai, "_admission", threading.Lock())
    monkeypatch.setattr(
        xai, "load", lambda *_: {"fields": {"code": "SECRET_CODE", "problem": "SECRET_PROBLEM"}}
    )
    monkeypatch.setattr(xai.limits, "hit", Mock())
    monkeypatch.setattr(xai, "score", Mock(return_value=SCORES))


@pytest.mark.parametrize("failure", [TimeoutError, ValueError])
def test_rewrite_failure_uses_template(request_setup, monkeypatch, failure):
    monkeypatch.setattr(xai, "rewrite", Mock(side_effect=failure))
    result = xai.explain(HINT_ID, USER)
    assert result == {"text": f"{SAMPLE} {xai.WARNING}", "kind": "mẫu"}


def test_cloud_payload_contains_only_template(request_setup, monkeypatch):
    response = {"choices": [{"message": {"content": REWRITE}}]}
    urlopen = Mock(return_value=io.BytesIO(json.dumps(response).encode()))
    monkeypatch.setattr(hint.urllib.request, "urlopen", urlopen)
    result = xai.explain(HINT_ID, USER)
    assert result == {"text": f"{REWRITE} {xai.WARNING}", "kind": "viết lại"}
    (request,) = urlopen.call_args.args
    urlopen.assert_called_once_with(request, timeout=xai.REWRITE_TIMEOUT)
    assert request.full_url == hint.OLLAMA_URL + "/v1/chat/completions"
    assert request.get_method() == "POST"
    assert json.loads(request.data) == {
        "model": hint.MODEL,
        "messages": [{"role": "system", "content": xai.REWRITE}, {"role": "user", "content": SAMPLE}],
        "temperature": 0,
        "max_tokens": 600,
    }
    assert b"SECRET" not in request.data
    xai.limits.hit.assert_called_once_with("chat", USER.id)


def test_scoring_timeout_and_busy(request_setup: None, monkeypatch: pytest.MonkeyPatch) -> None:
    unblock = threading.Event()
    monkeypatch.setattr(xai, "SCORE_TIMEOUT", 0.02)

    def blocked_score(_snapshot: object, deadline: float, _epoch: int) -> object:
        unblock.wait()
        # The caller's timed wait can expire before a coarse platform clock advances.
        while time.monotonic() < deadline:
            time.sleep(0.001)
        return SCORES

    monkeypatch.setattr(xai, "score", blocked_score)
    cloud = Mock()
    monkeypatch.setattr(xai, "rewrite", cloud)
    try:
        with pytest.raises(HTTPException, match=xai.UNAVAILABLE):
            xai.explain(HINT_ID, USER)
        with pytest.raises(HTTPException, match=xai.BUSY):
            xai.explain(HINT_ID, USER)
    finally:
        unblock.set()
    assert xai._admission.acquire(timeout=1)
    xai._admission.release()
    cloud.assert_not_called()


def test_hint_arrival_interrupts_ablation():
    epoch = xai._hint_epoch
    with xai.hint_in_progress():
        with pytest.raises(HTTPException, match=xai.BUSY):
            xai._yield_to_hints(epoch)
    with pytest.raises(HTTPException, match=xai.BUSY):
        xai._yield_to_hints(epoch)
