"""Auth endpoints — hợp đồng /api/v1/auth/* giữ nguyên như bản cũ."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.container import AppContainer
from ktoxz.deps import get_container, get_db
from ktoxz.errors import ApiError
from ktoxz.logging_setup import get_logger
from ktoxz.models import Session, User, utcnow
from ktoxz.ports import JsonDict
from ktoxz.security import hash_password, hash_token, verify_password
from ktoxz.serializers import user_dto
from ktoxz.services.auth_service import (
    SESSION_COOKIE,
    clear_session,
    create_session,
    get_current_user,
    require_csrf,
    set_session_cookies,
)
from ktoxz.services.auth_service import login as do_login

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=0, max_length=128)


class PasswordBody(BaseModel):
    currentPassword: str = Field(max_length=128)
    newPassword: str = Field(min_length=8, max_length=128)


@router.post("/login")
async def login(
    body: LoginBody,
    request: Request,
    response: JSONResponse,
    db: AsyncSession = Depends(get_db),
    container: AppContainer = Depends(get_container),
) -> JsonDict:
    container.login_limiter.check(request.client.host if request.client else "unknown")
    user = await do_login(db, body.username, body.password)
    await db.execute(delete(Session).where(Session.expires_at <= datetime.now(UTC)))
    token, csrf = await create_session(db, user, container.settings)
    await db.commit()
    set_session_cookies(response, token, csrf, container.settings)
    return {"user": user_dto(user)}


@router.post("/logout")
async def logout(
    request: Request,
    response: JSONResponse,
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    await clear_session(db, request, response)
    await db.commit()
    return {"loggedOut": True}


@router.get("/me")
async def me(request: Request, db: AsyncSession = Depends(get_db)) -> JsonDict:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return {"user": None}
    try:
        user = await get_current_user(request, db)
    except ApiError:  # phiên hết hạn hoặc user bị khóa: coi như chưa đăng nhập
        return {"user": None}
    return {"user": user_dto(user)}


@router.patch("/password")
async def change_password(
    body: PasswordBody,
    request: Request,
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    r = await db.execute(select(User).where(User.id == user.id))
    current = r.scalar_one()
    if not verify_password(body.currentPassword, current.password_hash):
        raise ApiError("CURRENT_PASSWORD_INVALID", "Mật khẩu hiện tại không đúng", 400)
    current.password_hash = hash_password(body.newPassword)
    current.must_change_password = False
    current.updated_at = utcnow()
    # Thu hồi mọi phiên khác, giữ phiên đang dùng
    token = request.cookies.get(SESSION_COOKIE) or ""
    await db.execute(
        delete(Session).where(Session.user_id == user.id, Session.token_hash != hash_token(token))
    )
    await db.commit()
    return {"user": user_dto(current)}
