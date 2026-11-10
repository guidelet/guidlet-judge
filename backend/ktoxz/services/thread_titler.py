"""Đặt tiêu đề cho hội thoại sau lượt đầu tiên."""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.exc import SQLAlchemyError

from ktoxz.adapters.database import Database
from ktoxz.domain.titles import (
    DEFAULT_THREAD_TITLE,
    TITLE_SYSTEM_PROMPT,
    fallback_title,
    title_from_model_output,
)
from ktoxz.errors import ModelProviderError
from ktoxz.logging_setup import get_logger
from ktoxz.models import AssistantMessage, AssistantThread
from ktoxz.ports import ChatModel

log = get_logger(__name__)

SEED_CHARS = 600


class ThreadTitler:
    """Sinh tiêu đề bằng model phụ trợ; không ghi đè tên người dùng đã đặt.

    Args:
        database: Kết nối DB.
        chat_model: Model chat phụ trợ.
    """

    def __init__(self, database: Database, chat_model: ChatModel) -> None:
        self._db = database
        self._chat = chat_model

    async def autotitle(self, thread_id: str) -> None:
        """Chạy nền sau run_completed. Lỗi DB được log, không làm hỏng run đã xong."""
        try:
            seed = await self._first_message_if_untitled(thread_id)
            if seed is None:
                return
            title = await self._generate(seed)
            if not title:
                return
            async with self._db.session_scope() as db:
                r = await db.execute(sa.select(AssistantThread).where(AssistantThread.id == thread_id))
                t = r.scalar_one_or_none()
                if t is None or (t.title or "").strip() != DEFAULT_THREAD_TITLE:
                    return
                t.title = title[:200]
            log.info("thread_autotitled", thread=thread_id, title=title)
        except SQLAlchemyError as e:
            log.warning("thread_autotitle_failed", thread=thread_id, error=str(e)[:160])

    async def _first_message_if_untitled(self, thread_id: str) -> str | None:
        async with self._db.session_scope() as db:
            r = await db.execute(sa.select(AssistantThread).where(AssistantThread.id == thread_id))
            t = r.scalar_one_or_none()
            if t is None or (t.title or "").strip() != DEFAULT_THREAD_TITLE:
                return None
            n = await db.execute(
                sa.select(sa.func.count())
                .select_from(AssistantMessage)
                .where(AssistantMessage.thread_id == t.id, AssistantMessage.role == "user")
            )
            if int(n.scalar_one()) != 1:
                return None
            r2 = await db.execute(
                sa.select(AssistantMessage)
                .where(AssistantMessage.thread_id == t.id, AssistantMessage.role == "user")
                .order_by(AssistantMessage.sequence)
                .limit(1)
            )
            first = r2.scalar_one_or_none()
            if first is None:
                return None
            return (first.content or "").strip()[:SEED_CHARS]

    async def _generate(self, seed: str) -> str | None:
        if not seed:
            return None
        try:
            raw = await self._chat.chat(
                [{"role": "system", "content": TITLE_SYSTEM_PROMPT}, {"role": "user", "content": seed}],
                temperature=0.3,
                max_tokens=48,
                json_mode=True,
            )
        except ModelProviderError as e:
            # Tiêu đề chỉ là tiện ích hiển thị, không phải dữ liệu sinh/thực nghiệm (E3):
            # model lỗi thì lấy đầu tin nhắn làm tiêu đề, và log lại.
            log.info("thread_autotitle_llm_fallback", error=str(e)[:120])
            return fallback_title(seed)
        title = title_from_model_output(raw)
        if title is None:
            return fallback_title(seed)
        return title or None
