"""Phạm vi quyền của một lượt chạy assistant."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RunScope:
    """Ai đang chạy lượt này; tool lọc dữ liệu theo đây, không theo model.

    Attributes:
        run_id: Id run.
        user_id: Chủ hội thoại.
        thread_id: Id hội thoại.
        is_admin: Chủ hội thoại có quyền ADMIN.
    """

    run_id: str
    user_id: str
    thread_id: str
    is_admin: bool = False
