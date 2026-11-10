"""Xác thực: login, phiên cookie HttpOnly, CSRF double-submit, phân quyền."""

from __future__ import annotations

import secrets
import time as _time
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.config import get_settings
from ktoxz.db import get_db
from ktoxz.models import Session, User
from ktoxz.security import (
    constant_time_eq,
    hash_password,
    hash_token,
    new_csrf_token,
    new_session_token,
    verify_password,
)

SESSION_COOKIE = "ktoxz_session"
CSRF_COOKIE = "ktoxz_csrf"


class ApiError(HTTPException):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(status_code=status_code, detail=message)
        self.error_code = code
        self.error_message = message


async def login(db: AsyncSession, username: str, password: str) -> User:
    r = await db.execute(select(User).where(func.lower(User.username) == username.strip().lower()))
    user = r.scalar_one_or_none()
    if user is None or not user.active or not verify_password(password, user.password_hash):
        raise ApiError("INVALID_CREDENTIALS", "Username hoặc mật khẩu không đúng", 401)
    return user


async def create_session(db: AsyncSession, user: User) -> tuple[str, str]:
    token = new_session_token()
    csrf = new_csrf_token()
    s = get_settings()
    db.add(
        Session(
            user_id=user.id,
            token_hash=hash_token(token),
            csrf_token=csrf,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=s.session_ttl_hours),
        )
    )
    await db.flush()
    return token, csrf


def set_session_cookies(response: Response, token: str, csrf: str) -> None:
    s = get_settings()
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
    r = await db.execute(select(Session).where(Session.token_hash == hash_token(token)))
    sess = r.scalar_one_or_none()
    if sess is None or sess.expires_at < datetime.now(timezone.utc):
        raise ApiError("unauthorized", "Phiên không hợp lệ hoặc đã hết hạn", 401)
    r = await db.execute(select(User).where(User.id == sess.user_id))
    user = r.scalar_one_or_none()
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


# --- Giới hạn tốc độ đăng nhập đơn giản (theo IP, trong bộ nhớ) ---

_login_attempts: dict[str, list[float]] = {}
_RATE_WINDOW = 300.0
_RATE_MAX = 20


def check_login_rate(ip: str) -> None:
    now = _time.time()
    window = [t for t in _login_attempts.get(ip, []) if now - t < _RATE_WINDOW]
    if len(window) >= _RATE_MAX:
        raise ApiError("rate_limited", "Quá nhiều lần thử — thử lại sau ít phút", 429)
    window.append(now)
    _login_attempts[ip] = window


def random_request_key() -> str:
    return secrets.token_hex(16)
