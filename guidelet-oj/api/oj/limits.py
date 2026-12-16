"""Giới hạn tần suất trong bộ nhớ (một tiến trình). Khi vượt, trả 429 kèm số phút cần chờ."""

import math
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from .config import trust_cf_header

_lock = threading.Lock()
_hits: dict = defaultdict(deque)

# (số lần, cửa sổ giây)
RULES = {
    "register": (5, 3600),  # theo IP
    "login": (10, 600),  # theo IP
    "login_user": (8, 600),  # theo tên đăng nhập
    "chat": (40, 3600),  # tin nhắn Guidelet AI / trợ lý, theo người dùng
    "run": (120, 3600),  # chạy thử
    "submit": (60, 3600),  # nộp bài
    "create": (6, 86400),  # tạo đề mới
}


def hit(rule, key):
    n, win = RULES[rule]
    now = time.time()
    k = (rule, key)
    with _lock:
        q = _hits[k]
        while q and q[0] <= now - win:
            q.popleft()
        if len(q) >= n:
            wait = math.ceil((q[0] + win - now) / 60)
            raise HTTPException(
                429,
                f"Bạn thao tác hơi nhiều. Thử lại sau khoảng {wait} phút.",
                headers={"Retry-After": str(int(q[0] + win - now))},
            )
        q.append(now)


def client_ip(request: Request) -> str:
    if trust_cf_header() and (forwarded := request.headers.get("cf-connecting-ip")):
        return forwarded
    return request.client.host if request.client else "?"
