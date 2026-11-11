"""Chuẩn hóa tiêu đề hội thoại do model sinh."""

from __future__ import annotations

import json
import re

DEFAULT_THREAD_TITLE = "Hội thoại mới"
MAX_TITLE_CHARS = 80

TITLE_SYSTEM_PROMPT = (
    "Bạn viết tiêu đề ngắn cho một hội thoại với trợ lý AI của nền tảng chấm bài. "
    'Trả về đúng một JSON object dạng {"title": "..."} không kèm gì khác. '
    "Tiêu đề: cùng ngôn ngữ với tin nhắn, tối đa 6 từ, mô tả đúng chủ đề, "
    "không dấu ngoặc kép, không dấu chấm kết, không dùng các từ như Hội thoại, Trò chuyện, Chat."
)


def clean_title(s: str) -> str:
    """Bỏ khoảng trắng thừa, dấu nháy, dấu câu cuối; cắt còn 80 ký tự."""
    s = re.sub(r"\s+", " ", (s or "").strip().strip("\"'`").strip())
    for _ in range(3):
        s = s.rstrip(".…!?").rstrip("\"'` ").rstrip(".…!?")
    return s[:MAX_TITLE_CHARS].strip()


def _load_json_object(raw: str) -> object:
    try:
        return json.loads(raw)
    except ValueError:
        # model hay bọc JSON trong ```json fence hoặc kèm chữ: lấy object đầu tiên
        m = re.search(r"\{.*\}", raw or "", re.S)
        if m is None:
            return None
        try:
            return json.loads(m.group(0))
        except ValueError:
            return None


def title_from_model_output(raw: str) -> str | None:
    """Rút tiêu đề từ phản hồi model.

    Args:
        raw: Phản hồi thô, kỳ vọng `{"title": "..."}`.

    Returns:
        Tiêu đề đã làm sạch; chuỗi rỗng nếu model trả JSON với tiêu đề rỗng (không đặt tên);
        None nếu phản hồi không dùng được (người gọi dùng `fallback_title`).
    """
    data = _load_json_object(raw)
    if isinstance(data, dict):
        return clean_title(str(data.get("title", "")))
    cleaned = clean_title(raw or "")
    if cleaned and len(cleaned) <= MAX_TITLE_CHARS:
        return cleaned
    return None


def fallback_title(seed: str) -> str | None:
    """Tiêu đề lấy từ đầu tin nhắn khi không gọi được model."""
    return clean_title(seed[:60]) or None
