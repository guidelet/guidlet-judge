"""Quản trị user (F4) — admin only."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.deps import get_db
from ktoxz.errors import ApiError
from ktoxz.models import Session, Submission, User, new_id, utcnow
from ktoxz.ports import JsonDict
from ktoxz.security import hash_password
from ktoxz.serializers import user_dto
from ktoxz.services.auth_service import require_admin

router = APIRouter(prefix="/api/v1/users", tags=["users"])

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")


def _validate_username(username: str) -> str:
    username = username.strip()
    if not USERNAME_RE.match(username):
        raise ApiError(
            "INVALID_USERNAME",
            "Username cần 3-32 ký tự: chữ, số, dấu chấm, gạch ngang hoặc gạch dưới",
            400,
        )
    return username


def _validate_password(password: str) -> str:
    if len(password) < 8 or len(password) > 128:
        raise ApiError("INVALID_PASSWORD", "Mật khẩu cần từ 8 đến 128 ký tự", 400)
    return password


class CreateUserBody(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=128)
    role: str = "USER"


class UpdateUserBody(BaseModel):
    role: str | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


@router.get("")
async def list_users(
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    r = await db.execute(
        select(User, func.count(Submission.id))
        .outerjoin(Submission, Submission.user_id == User.id)
        .group_by(User.id)
        .order_by(User.created_at)
    )
    return {"users": [user_dto(u, submission_count=count) for u, count in r.fetchall()]}


@router.post("", status_code=201)
async def create_user(
    body: CreateUserBody,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    username = _validate_username(body.username)
    _validate_password(body.password)
    role = "ADMIN" if body.role == "ADMIN" else "USER"
    existing = await db.execute(select(User).where(func.lower(User.username) == username.lower()))
    if existing.scalar_one_or_none() is not None:
        raise ApiError("USERNAME_EXISTS", "Username đã tồn tại", 409)
    user = User(
        id=new_id("usr"),
        username=username,
        password_hash=hash_password(body.password),
        role=role,
        must_change_password=True,
    )
    db.add(user)
    await db.commit()
    return {"user": user_dto(user)}


@router.patch("/{user_id}")
async def update_user(
    user_id: str,
    body: UpdateUserBody,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    r = await db.execute(select(User).where(User.id == user_id))
    user = r.scalar_one_or_none()
    if user is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy user", 404)

    role = user.role
    if body.role is not None:
        if body.role not in ("ADMIN", "USER"):
            raise ApiError("VALIDATION_ERROR", "role phải là ADMIN hoặc USER", 400)
        role = body.role
    active = user.active if body.active is None else body.active
    if user.id == admin.id and (role != "ADMIN" or not active):
        raise ApiError("CANNOT_LOCK_SELF", "Admin không thể tự hạ quyền hoặc khóa tài khoản của mình", 400)

    user.role = role
    user.active = active
    if body.password is not None:
        _validate_password(body.password)
        user.password_hash = hash_password(body.password)
        user.must_change_password = True
    user.updated_at = utcnow()
    if not active or body.password is not None:
        await db.execute(delete(Session).where(Session.user_id == user.id))
    await db.commit()
    return {"user": user_dto(user)}
