"""Giới hạn đăng nhập theo IP, dùng đồng hồ giả (T3)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from ktoxz.errors import ApiError
from ktoxz.services.auth_service import LoginRateLimiter


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t

    def now(self) -> datetime:
        return datetime.fromtimestamp(self.t, UTC)


def test_blocks_after_max_attempts_then_recovers() -> None:
    clock = FakeClock()
    limiter = LoginRateLimiter(clock, window_seconds=60, max_attempts=2)
    limiter.check("1.2.3.4")
    limiter.check("1.2.3.4")
    with pytest.raises(ApiError) as err:
        limiter.check("1.2.3.4")
    assert err.value.status_code == 429
    limiter.check("5.6.7.8")  # IP khác không bị ảnh hưởng
    clock.t += 61
    limiter.check("1.2.3.4")
