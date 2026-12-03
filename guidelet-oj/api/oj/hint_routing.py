"""Định tuyến câu hỏi trong chế độ Học."""
import hashlib
import os
import re
import time
import unicodedata

from . import db

NO_BASIS = "Mình chưa đủ căn cứ để đưa gợi ý cho đoạn mã này."
LOCKED = "Lời giải đang khóa. Hãy dùng nút “Lời giải” nếu bạn muốn mở."

_SOLUTION = re.compile(r"\b(lời giải|đáp án|solution|code hoàn chỉnh|code đầy đủ)\b")
_META = re.compile(r"trả lời (ngắn|dài|cụt)|bạn là (ai|gì)|mô hình nào|\bai tạo ra bạn\b|"
                   r"\b(cảm ơn|xin chào|chào bạn|hello|hi|thank you)\b|"
                   r"\b(tại sao|sao|vì sao) bạn (lặp|nói|không trả lời|cứ trả lời)\b")
_HINT = re.compile(r"\b(bí|bế tắc|mắc kẹt|không biết bắt đầu|"
                   r"cho (mình|em|tớ|tôi) một manh mối|give me a hint|"
                   r"(gợi ý|hint)( (đi|tiếp|thêm|nữa|nhé|với|ạ|[123]))*)\b")
_ABOUT_HINT = re.compile(r"(vì sao|tại sao|ý bạn|(?:nghĩa là gì|có nghĩa gì)|giải thích|dòng \d+|gợi ý (trước|này|đó|vừa rồi|của bạn))")


def env_enabled():
    return os.environ.get("OJ_TEXT_HINT_ROUTING", "1") == "1"


def enabled():
    return env_enabled() and db.get_setting("text_hint_routing", "1") == "1"


def classify(message):
    text = " ".join(unicodedata.normalize("NFC", message).casefold().split())
    if _META.search(text):
        return "meta"
    if _SOLUTION.search(text) and not re.search(r"\b(không|đừng|chưa) (cần |cho |đưa |lộ )?(lời giải|đáp án|solution)", text):
        return "solution"
    if _HINT.search(text) and not _ABOUT_HINT.search(text):
        return "hint"
    if re.search(r"\b(sai|lỗi|wa|tle|mle|re|giải thích|ý bạn|nghĩa là gì|dòng|gợi ý)\b", text):
        return "followup"
    return "meta"


def digest(code):
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def basis(text, meta, code, level, submission_id=None):
    if not text or not meta.get("served_by", "").startswith("m2:") or meta.get("fallback_reason"):
        return None
    return {"text": text, "level": level, "diagnosis": meta.get("diagnosis"),
            "code_sha256": digest(code), "submission_id": submission_id}

def respond(user, problem, thread, request, emit, level):
    """Run at most one acquisition, followed by a bounded dialogue response."""
    from . import agent, hint

    begin = time.monotonic()
    route = classify(request.message)
    meta = {"served_by": "agent", "fallback_reason": None, "latency_s": 0}
    last = thread.last_hint
    current = last if last and last["code_sha256"] == digest(request.code) else None
    saved = None
    if route == "solution" and thread.hint_level < 4:
        answer = LOCKED
    elif route in {"hint", "followup"}:
        if route == "hint" or current is None:
            requested_level = min(3, max(thread.hint_level, current["level"] if current else 0) + 1) if route == "hint" else 1
            original, meta = hint.answer(user, problem, request.code, request.language, requested_level,
                                         "hoc", emit, lambda: None, grounded=True, record=False)
            saved = basis(original, meta, request.code, requested_level)
            current = saved
            if saved and route == "hint":
                level = max(level, requested_level)
        meta = {**meta, "served_by": "m2+agent" if current else "agent"}
        answer = agent.discuss(thread, request.message, current, current["level"] if current else 1, needs_basis=True)
    else:
        answer = agent.discuss(thread, request.message, None, min(level, 3))
    meta["latency_s"] = round(time.monotonic() - begin, 1)
    hint.trajectory(user, problem, "hoc", min(level, 3), meta, answer, kind="hint_text_chat")
    emit("hint_source", hint.source(meta))
    return answer, meta, saved, level
