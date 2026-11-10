"""Ghép kết quả tool dưới ngưỡng độ dài."""

from __future__ import annotations

SEPARATOR = "\n\n---\n\n"


def join_budgeted(parts: list[str], cap: int) -> str:
    """Ghép các khối kết quả nguyên vẹn dưới `cap` ký tự.

    Không cắt giữa khối: UUID bị cắt cụt khiến model gọi tool theo với id hỏng.

    Args:
        parts: Các khối văn bản theo thứ tự ưu tiên.
        cap: Ngưỡng ký tự; khối đầu tiên luôn được giữ.

    Returns:
        Văn bản đã ghép, kèm ghi chú số khối bị lược bỏ nếu có.
    """
    out: list[str] = []
    used = 0
    dropped = 0
    for p in parts:
        if used + len(p) + 5 > cap and out:
            dropped += 1
            continue
        out.append(p)
        used += len(p) + 5
    text = SEPARATOR.join(out)
    if dropped:
        text += (
            f"\n\n(đã lược bỏ {dropped} kết quả ít liên quan hơn do giới hạn độ dài — "
            "thu hẹp truy vấn nếu cần)"
        )
    return text
