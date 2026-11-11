"""Rút và làm sạch tiêu đề hội thoại."""

from __future__ import annotations

from ktoxz.domain.titles import clean_title, fallback_title, title_from_model_output


def test_clean_title_strips_quotes_and_punctuation() -> None:
    assert clean_title('  "Tổng   hai số."  ') == "Tổng hai số"


def test_title_from_json() -> None:
    assert title_from_model_output('{"title": "Bài tổng hai số"}') == "Bài tổng hai số"


def test_title_from_fenced_json() -> None:
    assert title_from_model_output('```json\n{"title": "Hàng đợi chấm"}\n```') == "Hàng đợi chấm"


def test_empty_json_title_means_no_title() -> None:
    assert title_from_model_output('{"title": ""}') == ""


def test_long_plain_text_is_truncated() -> None:
    assert title_from_model_output("x" * 200) == "x" * 80


def test_blank_output_returns_none() -> None:
    assert title_from_model_output('  ""  ') is None


def test_fallback_uses_message_head() -> None:
    assert fallback_title("Có bài nào về đồ thị không?") == "Có bài nào về đồ thị không"
    assert fallback_title("") is None
