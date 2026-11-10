"""Ghép kết quả tool dưới ngưỡng ký tự."""

from __future__ import annotations

from ktoxz.domain.text_budget import join_budgeted


def test_keeps_whole_blocks_under_cap() -> None:
    assert join_budgeted(["aaa", "bbb"], 100) == "aaa\n\n---\n\nbbb"


def test_drops_blocks_over_cap_and_notes_it() -> None:
    out = join_budgeted(["a" * 50, "b" * 50, "c" * 10], 70)
    assert "b" * 50 not in out
    assert "c" * 10 in out
    assert "đã lược bỏ 1 kết quả" in out


def test_first_block_always_kept() -> None:
    assert join_budgeted(["x" * 500], 10) == "x" * 500
