"""Hồ sơ người dùng: ảnh đại diện, tên hiển thị (7 ngày đổi một lần), bio Markdown có ảnh và liên kết.

Rào chắn:
- Ảnh: chỉ nhận ảnh thật (Pillow mở và vẽ lại), ≤ 5 MB, ≤ 40 MP; lưu lại thành WebP mới (bỏ EXIF/metadata),
  avatar cắt vuông 256 px, ảnh bio rộng tối đa 1200 px. Tên file = băm nội dung, phục vụ từ /api/media.
- Bio: ≤ 2000 ký tự, ≤ 40 dòng, không HTML thô, ảnh chỉ từ /api/media của chính hệ thống (≤ 4 ảnh),
  liên kết chỉ http(s) hoặc đường dẫn nội bộ (≤ 10 liên kết). Phía client còn lọc HTML thêm một lần.
- Tên hiển thị: 2–40 ký tự sau khi bỏ ký tự điều khiển/vô hình, không mạo danh quản trị/hệ thống.
"""

import base64
import binascii
import hashlib
import io
import logging
import re
import time
import unicodedata

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import db, limits
from .auth import _me, current_user
from .config import DATA
from .static_files import resolve_inside, resolve_static

router = APIRouter(tags=["profile"])
MEDIA = DATA / "media"
MEDIA.mkdir(parents=True, exist_ok=True)
NAME_COOLDOWN = 7 * 86400
MAX_UPLOAD = 5 * 1024 * 1024
limits.RULES.setdefault("upload", (30, 86400))
limits.RULES.setdefault("bio", (30, 3600))

_INVISIBLE = re.compile(r"[\u0000-\u001f\u007f-\u009f­͏؜ᅟᅠ឴឵᠎​-‏‪-‮⁠-⁯ㅤ︀-️﻿ﾠ]")
_RESERVED = re.compile(
    r"(admin|quan\s*tri|qu[aả]n\s*tr[iị]|moderator|guidelet|h[eệ]\s*th[oố]ng|system|support)", re.IGNORECASE
)


def clean_name(raw: str) -> str:
    s = unicodedata.normalize("NFC", raw or "")
    s = _INVISIBLE.sub("", s)
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _strip_accents(s):
    return (
        "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
        .replace("đ", "d")
        .replace("Đ", "D")
    )


def check_name(name: str, role: str):
    if not 2 <= len(name) <= 40:
        raise HTTPException(422, "Tên hiển thị dài 2–40 ký tự")
    if not re.search(r"\w", name):
        raise HTTPException(422, "Tên hiển thị cần có chữ hoặc số")
    if role != "ADMIN" and (_RESERVED.search(name) or _RESERVED.search(_strip_accents(name))):
        raise HTTPException(422, "Tên này dễ gây nhầm với quản trị viên hoặc hệ thống; hãy chọn tên khác")
    if re.search(r"(https?://|www\.|\.(com|net|vn|io)\b)", name, re.IGNORECASE):
        raise HTTPException(422, "Tên hiển thị không được chứa đường dẫn")


# ---------- ảnh ----------
class Upload(BaseModel):
    data: str = Field(max_length=MAX_UPLOAD * 4 // 3 + 200)  # data URL hoặc base64
    kind: str = "bio"  # avatar | bio


def _store_image(raw: bytes, kind: str) -> str:
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 40_000_000
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "Ảnh lớn hơn 5 MB")
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            probe.verify()
        im = Image.open(io.BytesIO(raw))
        if im.format not in ("PNG", "JPEG", "WEBP", "GIF"):
            raise ValueError(im.format)
        im.seek(0)
        im = ImageOps.exif_transpose(im)
        im = im.convert("RGBA") if im.mode in ("RGBA", "LA", "P") else im.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        logging.getLogger(__name__).info("Không đọc được ảnh tải lên: %s", type(exc).__name__)
        raise HTTPException(422, "Tệp không phải ảnh PNG, JPEG, WebP hoặc GIF hợp lệ") from exc
    if kind == "avatar":
        side = min(im.size)
        left, top = (im.width - side) // 2, (im.height - side) // 2
        im = im.crop((left, top, left + side, top + side)).resize((256, 256), Image.LANCZOS)
    else:
        if im.width > 1200:
            im = im.resize((1200, round(im.height * 1200 / im.width)), Image.LANCZOS)
        if im.height > 2400:
            im = im.crop((0, 0, im.width, 2400))
    out = io.BytesIO()
    im.save(out, "WEBP", quality=85, method=4)  # vẽ lại: bỏ metadata, bỏ mọi payload lạ
    b = out.getvalue()
    name = hashlib.sha256(b).hexdigest()[:24] + ".webp"
    path = resolve_inside(MEDIA, name)
    if path is None:
        raise HTTPException(500, "Không lưu được ảnh")
    path.write_bytes(b)
    return name


@router.post("/api/me/media")
def upload(r: Upload, u=Depends(current_user)):
    limits.hit("upload", u.id)
    if r.kind not in ("avatar", "bio"):
        raise HTTPException(422, "kind phải là avatar hoặc bio")
    b64 = r.data.split(",", 1)[1] if r.data.startswith("data:") else r.data
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "Dữ liệu ảnh không hợp lệ") from exc
    name = _store_image(raw, r.kind)
    url = f"/api/media/{name}"
    if r.kind == "avatar":
        with db.SessionLocal() as s:
            x = s.get(db.User, u.id)
            x.avatar = url
            s.commit()
            return {"url": url, "me": _me(x)}
    return {"url": url, "markdown": f"![ảnh]({url})"}


@router.delete("/api/me/avatar")
def remove_avatar(u=Depends(current_user)):
    with db.SessionLocal() as s:
        x = s.get(db.User, u.id)
        x.avatar = None
        s.commit()
        return _me(x)


@router.get("/api/media/{name}")
def media(name: str) -> FileResponse:
    if not re.fullmatch(r"[0-9a-f]{24}\.webp", name):
        raise HTTPException(404)
    f = resolve_static(MEDIA, name)
    if f is None:
        raise HTTPException(404)
    return FileResponse(
        f,
        media_type="image/webp",
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


# ---------- tên hiển thị + bio ----------
_IMG = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_LINK = re.compile(r"(?<!!)\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_AUTOLINK = re.compile(r"https?://[^\s)>\]]+", re.IGNORECASE)
_REFDEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*\S+", re.MULTILINE)


def check_bio(bio: str) -> str:
    bio = unicodedata.normalize("NFC", bio or "").replace("\r\n", "\n")
    bio = _INVISIBLE.sub(lambda m: m.group(0) if m.group(0) in "\n\t" else "", bio).strip()
    if len(bio) > 2000:
        raise HTTPException(422, "Bio tối đa 2000 ký tự")
    if bio.count("\n") >= 40:
        raise HTTPException(422, "Bio tối đa 40 dòng")
    if re.search(r"<\s*/?\s*[a-zA-Z!?]", bio):
        raise HTTPException(422, "Bio không nhận thẻ HTML; hãy dùng Markdown")
    if _REFDEF.search(bio):
        raise HTTPException(422, "Hãy viết liên kết dạng [chữ](https://...) thay cho liên kết tham chiếu")
    imgs = _IMG.findall(bio)
    if len(imgs) > 4:
        raise HTTPException(422, "Bio tối đa 4 ảnh")
    for url in imgs:
        if (
            not re.fullmatch(r"/api/media/[0-9a-f]{24}\.webp", url)
            or resolve_static(MEDIA, url.rsplit("/", 1)[1]) is None
        ):
            raise HTTPException(
                422, "Ảnh trong bio phải tải lên bằng nút “Chèn ảnh” (không nhận ảnh từ trang khác)"
            )
    links = _LINK.findall(_IMG.sub("", bio))
    bare = _AUTOLINK.findall(_LINK.sub("", _IMG.sub("", bio)))
    if len(links) + len(bare) > 10:
        raise HTTPException(422, "Bio tối đa 10 liên kết")
    for url in links:
        if not (
            re.match(r"https?://[^\s/]+\.[^\s/]+", url, re.IGNORECASE)
            or re.fullmatch(r"/[A-Za-z0-9/_\-.#?=&%]*", url)
            and not url.startswith("//")
        ):
            raise HTTPException(
                422, f"Liên kết không hợp lệ: {url[:60]} (chỉ nhận http(s):// hoặc đường dẫn trong trang)"
            )
    for url in links + bare:
        if len(url) > 300:
            raise HTTPException(422, "Liên kết quá dài")
    return bio


class ProfileIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=4000)


@router.put("/api/me/profile")
def update_profile(r: ProfileIn, u=Depends(current_user)):
    limits.hit("bio", u.id)
    with db.SessionLocal() as s:
        x = s.get(db.User, u.id)
        if r.display_name is not None:
            name = clean_name(r.display_name)
            if name != (x.display_name or x.username):
                check_name(name, x.role)
                wait = (x.name_changed_at or 0) + NAME_COOLDOWN - time.time()
                if wait > 0:
                    d = max(1, int(wait // 86400) + (1 if wait % 86400 else 0))
                    raise HTTPException(
                        429, f"Tên hiển thị chỉ đổi được 7 ngày một lần; còn khoảng {d} ngày nữa"
                    )
                taken = s.query(db.User).filter(db.User.id != x.id, db.User.display_name == name).first()
                if taken:
                    raise HTTPException(409, "Tên hiển thị này đã có người dùng")
                x.display_name = name
                x.name_changed_at = time.time()
        if r.bio is not None:
            x.bio = check_bio(r.bio)
        s.commit()
        return _me(x)
