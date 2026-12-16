import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException, Request

from . import db

COOKIE = "oj_session"


# ---------- auth ----------
def _hash(pw: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    return f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 200_000).hex()}"


def _check(pw: str, h: str) -> bool:
    _, salt, _ = h.split("$")
    return hmac.compare_digest(_hash(pw, salt), h)


def current_user(request: Request, required: bool = True) -> db.User | None:
    tok = request.cookies.get(COOKIE)
    if tok:
        with db.SessionLocal() as s:
            se = s.get(db.Session, hashlib.sha256(tok.encode()).hexdigest())
            if se and se.expires_at > time.time():
                u = s.get(db.User, se.user_id)
                if u and u.active:
                    return u
    if required:
        raise HTTPException(401, "Bạn cần đăng nhập")
    return None


def opt_user(request: Request) -> db.User | None:
    return current_user(request, required=False)


def _me(u: db.User) -> dict[str, object]:
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name or u.username,
        "consent_training": u.consent_training,
        "role": u.role,
        "must_change_password": u.must_change_password,
        "avatar": u.avatar,
        "bio": u.bio or "",
        "name_next_change_at": (u.name_changed_at or 0) + 7 * 86400 if u.name_changed_at else 0,
    }
