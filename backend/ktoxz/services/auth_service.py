"""Xác thực: login, phiên cookie HttpOnly, CSRF double-submit, phân quyền."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.config import Settings
from ktoxz.deps import get_db
from ktoxz.errors import ApiError
from ktoxz.models import Session, User
from ktoxz.ports import Clock
from ktoxz.security import (
    constant_time_eq,
    hash_token,
    new_csrf_token,
    new_session_token,
    verify_password,
)

SESSION_COOKIE = "ktoxz_session"
CSRF_COOKIE = "ktoxz_csrf"


async def login(db: AsyncSession, username: str, password: str) -> User:
    r = await db.execute(select(User).where(func.lower(User.username) == username.strip().lower()))
    user = r.scalar_one_or_none()
    if user is None or not user.active or not verify_password(password, user.password_hash):
        raise ApiError("INVALID_CREDENTIALS", "Username hoặc mật khẩu không đúng", 401)
    return user


async def create_session(db: AsyncSession, user: User, settings: Settings) -> tuple[str, str]:
    token = new_session_token()
    csrf = new_csrf_token()
    s = settings
    db.add(
        Session(
            user_id=user.id,
            token_hash=hash_token(token),
            csrf_token=csrf,
            expires_at=datetime.now(UTC) + timedelta(hours=s.session_ttl_hours),
        )
    )
    await db.flush()
    return token, csrf


def set_session_cookies(response: Response, token: str, csrf: str, settings: Settings) -> None:
    s = settings
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=s.session_ttl_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=s.is_production,
        path="/",
    )
    # Cookie CSRF cố tình để JS đọc được (double-submit).
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=s.session_ttl_hours * 3600,
        httponly=False,
        samesite="lax",
        secure=s.is_production,
        path="/",
    )


async def clear_session(db: AsyncSession, request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        await db.execute(delete(Session).where(Session.token_hash == hash_token(token)))
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise ApiError("unauthorized", "Chưa đăng nhập", 401)
    sess_row = await db.execute(select(Session).where(Session.token_hash == hash_token(token)))
    sess = sess_row.scalar_one_or_none()
    if sess is None or sess.expires_at < datetime.now(UTC):
        raise ApiError("unauthorized", "Phiên không hợp lệ hoặc đã hết hạn", 401)
    user_row = await db.execute(select(User).where(User.id == sess.user_id))
    user = user_row.scalar_one_or_none()
    if user is None or not user.active:
        raise ApiError("unauthorized", "Người dùng không tồn tại hoặc bị khóa", 401)
    return user


def require_csrf(request: Request, user: User = Depends(get_current_user)) -> User:
    """CSRF double-submit cho mọi mutation qua cookie."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return user
    header = request.headers.get("x-csrf-token", "")
    cookie = request.cookies.get(CSRF_COOKIE, "")
    if not header or not cookie or not constant_time_eq(header, cookie):
        raise ApiError("csrf_failed", "Thiếu hoặc sai CSRF token", 403)
    return user


async def require_user(user: User = Depends(require_csrf)) -> User:
    return user


async def require_admin(user: User = Depends(require_csrf)) -> User:
    if user.role != "ADMIN":
        raise ApiError("FORBIDDEN", "Chỉ admin mới được thực hiện", 403)
    return user


def random_request_key() -> str:
    return secrets.token_hex(16)


class LoginRateLimiter:
    """Giới hạn số lần đăng nhập theo IP trong cửa sổ trượt, giữ trong bộ nhớ tiến trình.

    Args:
        clock: Nguồn thời gian (test dùng đồng hồ giả).
        window_seconds: Độ dài cửa sổ.
        max_attempts: Số lần tối đa trong cửa sổ.
    """

    def __init__(self, clock: Clock, window_seconds: float = 300.0, max_attempts: int = 20) -> None:
        self._clock = clock
        self._window = window_seconds
        self._max = max_attempts
        self._attempts: dict[str, list[float]] = {}

    def check(self, ip: str) -> None:
        """Ghi nhận một lần thử.

        Raises:
            ApiError: 429 khi vượt giới hạn.
        """
        now = self._clock.monotonic()
        window = [t for t in self._attempts.get(ip, []) if now - t < self._window]
        if len(window) >= self._max:
            raise ApiError("rate_limited", "Quá nhiều lần thử — thử lại sau ít phút", 429)
        window.append(now)
        self._attempts[ip] = window
