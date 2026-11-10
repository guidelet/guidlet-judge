"""Run orchestration cho assistant (F6): create → execute → event store → SSE.

Sự kiện được ghi vào run_events (append-only) TRƯỚC khi quan sát được;
SSE đọc lịch sử + poll. Client ngắt kết nối không hủy run.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator

import sqlalchemy as sa

from ktoxz.config import get_settings
from ktoxz.db import session_scope
from ktoxz.logging_setup import get_logger
from ktoxz.models import (
    AssistantMessage,
    AssistantThread,
    Run,
    RunEvent,
    ToolRun,
    new_id,
    utcnow,
)
from ktoxz.services.agent_tools import RunScope
from ktoxz.services.auth_service import ApiError
from ktoxz.services.harness_service import HarnessEvent, get_harness_service

log = get_logger(__name__)

SYSTEM_PROMPT = (
    "Bạn là trợ lý AI của KtoxzJudge — nền tảng chấm bài lập trình cạnh tranh. "
    "Bạn giúp người dùng tra cứu dữ liệu hệ thống qua công cụ: danh sách bài toán, đề bài, "
    "kết quả chấm, hàng đợi, các job sinh testcase và bộ test đã chứng nhận. "
    "Nguyên tắc: (1) luôn dùng công cụ để lấy dữ liệu thật, không đoán; "
    "(2) input testcase ẩn là bí mật — không bao giờ cố đọc hay tiết lộ; "
    "(3) khi thiếu id, gọi công cụ liệt kê trước; (4) trả lời bằng tiếng Việt, "
    "ngắn gọn, đúng dữ liệu công cụ trả về; (5) nếu một công cụ báo lỗi, đọc thông báo "
    "lỗi và tự sửa (ví dụ id sai) rồi thử lại."
)

# ---------------------------------------------------------------------------
# Tạo message + run
# ---------------------------------------------------------------------------


async def next_message_seq(db, thread_id: str) -> int:
    r = await db.execute(
        sa.select(sa.func.max(AssistantMessage.sequence)).where(AssistantMessage.thread_id == thread_id)
    )
    return int(r.scalar_one() or 0) + 1


async def create_user_message_run(
    db,
    *,
    thread: AssistantThread,
    user_id: str,
    is_admin: bool,
    content: str,
) -> tuple[AssistantMessage, Run]:
    content = (content or "").strip()
    if not content:
        raise ApiError("validation", "Nội dung tin nhắn trống", 400)
    if len(content) > 32_000:
        raise ApiError("validation", "Tin nhắn quá dài (tối đa 32.000 ký tự)", 400)
    if thread.active_run_id:
        r = await db.execute(sa.select(Run).where(Run.id == thread.active_run_id))
        active = r.scalar_one_or_none()
        if active is not None and active.status in ("queued", "running"):
            raise ApiError("run_active", "Hội thoại đang có lượt chạy — chờ hoặc dừng trước", 409)

    seq = await next_message_seq(db, thread.id)
    user_msg = AssistantMessage(
        thread_id=thread.id, sequence=seq, role="user", content=content, status="final"
    )
    db.add(user_msg)
    await db.flush()
    run = Run(
        thread_id=thread.id,
        request_key=secrets.token_hex(16),
        status="queued",
    )
    db.add(run)
    await db.flush()
    thread.active_run_id = run.id
    thread.updated_at = utcnow()
    await db.flush()
    return user_msg, run


async def _gather_history(db, thread_id: str, limit: int = 8) -> list[dict]:
    """Lấy vài lượt gần nhất làm ngữ cảnh (giữ prompt nhỏ)."""
    r = await db.execute(
        sa.select(AssistantMessage)
        .where(
            AssistantMessage.thread_id == thread_id,
            AssistantMessage.role.in_(("user", "assistant")),
            AssistantMessage.status == "final",
        )
        .order_by(AssistantMessage.sequence.desc())
        .limit(limit * 2)
    )
    msgs = list(reversed(r.scalars().all()))
    return [{"role": m.role, "content": (m.content or "")[:4000]} for m in msgs]


# ---------------------------------------------------------------------------
# Executor: sở hữu task chạy trong tiến trình; một run active mỗi thread
# ---------------------------------------------------------------------------


class _ExecContext:
    def __init__(self, *, run, thread, assistant_message) -> None:
        self.run = run
        self.thread = thread
        self.assistant_message = assistant_message


class RunExecutor:
    def __init__(self) -> None:
        self._tasks: dict[str, asyncio.Task] = {}
        self._cancel_flags: dict[str, bool] = {}

    def launch(self, run_id: str) -> None:
        if run_id in self._tasks and not self._tasks[run_id].done():
            return
        self._tasks[run_id] = asyncio.create_task(self._execute(run_id), name=f"run-{run_id}")

    async def request_cancel(self, run_id: str) -> None:
        self._cancel_flags[run_id] = True
        thread_id: str | None = None
        async with session_scope() as db:
            r = await db.execute(sa.select(Run).where(Run.id == run_id))
            run = r.scalar_one_or_none()
            if run is None:
                return
            run.cancel_requested = True
            if run.status == "queued":
                run.status = "cancelled"
                run.finished_at = utcnow()
                await _emit(db, run.id, "run_cancelled", {"run_id": run_id})
                await _clear_thread_active(db, run)
            thread_id = run.thread_id
        if thread_id:
            await get_harness_service().cancel(thread_id)

    async def _execute(self, run_id: str) -> None:
        settings = get_settings()
        try:
            async with session_scope() as db:
                r = await db.execute(sa.select(Run).where(Run.id == run_id))
                run = r.scalar_one_or_none()
                if run is None or run.status == "cancelled":
                    return
                r = await db.execute(sa.select(AssistantThread).where(AssistantThread.id == run.thread_id))
                thread = r.scalar_one()
                # message assistant placeholder cho lượt này
                r = await db.execute(
                    sa.select(AssistantMessage)
                    .where(AssistantMessage.run_id == run.id, AssistantMessage.role == "assistant")
                    .order_by(AssistantMessage.sequence.desc())
                    .limit(1)
                )
                am = r.scalar_one_or_none()
                if am is None:
                    seq = await next_message_seq(db, thread.id)
                    am = AssistantMessage(
                        thread_id=thread.id,
                        sequence=seq,
                        role="assistant",
                        content="",
                        status="streaming",
                        run_id=run.id,
                    )
                    db.add(am)
                    await db.flush()
                run.status = "running"
                run.started_at = utcnow()
                run.lease_expires_at = utcnow() + timedelta(seconds=settings.run_lease_seconds)
                await db.flush()
                await _emit(db, run.id, "run_started", {"run_id": run_id, "assistant_message_id": am.id})
                await _emit(db, run.id, "status_changed", {"status": "running"})
                ctx = _ExecContext(run=run, thread=thread, assistant_message=am)

            await self._run_stream(run_id, ctx)
        except asyncio.CancelledError:
            log.info("run_task_cancelled", run_id=run_id)
        except Exception as e:  # noqa: BLE001
            log.error("run_executor_crashed", run_id=run_id, error=str(e))
            with contextlib.suppress(Exception):
                async with session_scope() as db:
                    await _finalize_failed(db, run_id, f"Lỗi hệ thống: {e}")
        finally:
            self._tasks.pop(run_id, None)
            self._cancel_flags.pop(run_id, None)

    async def _run_stream(self, run_id: str, ctx: _ExecContext) -> None:
        settings = get_settings()
        harness = get_harness_service()

        async with session_scope() as db:
            user_row = await db.execute(
                sa.select(AssistantMessage)
                .where(
                    AssistantMessage.thread_id == ctx.thread.id,
                    AssistantMessage.role == "user",
                )
                .order_by(AssistantMessage.sequence.desc())
                .limit(1)
            )
            user_msg = user_row.scalar_one_or_none()
            user_text = user_msg.content if user_msg else ""
            owner = (
                await db.execute(
                    sa.text("SELECT role FROM users WHERE id = :uid"),
                    {"uid": ctx.thread.user_id},
                )
            ).fetchone()
            history = await _gather_history(db, ctx.thread.id, limit=6)
            # bỏ message user cuối (chính là input của lượt này) khỏi history
            history = [m for m in history if not (m["role"] == "user" and m["content"] == user_text)]

        scope = RunScope(
            run_id=run_id,
            user_id=str(ctx.thread.user_id),
            thread_id=str(ctx.thread.id),
            is_admin=bool(owner and owner[0] == "ADMIN"),
        )
        user_envelope = (
            f"{user_text}\n\n(Gợi ý: dùng công cụ khi cần dữ liệu hệ thống; trả lời tự nhiên với người dùng.)"
        )

        token_buf: list[str] = []
        usage_total = {"input_tokens": 0, "output_tokens": 0}
        last_flush = 0.0
        last_lease = 0.0
        err: str | None = None
        finished = False

        async def consume() -> None:
            nonlocal last_flush, last_lease, finished
            loop_time = asyncio.get_event_loop().time
            last_flush = loop_time()
            async for ev in harness.stream(
                scope=scope,
                system_prompt=SYSTEM_PROMPT,
                history=history,
                user_envelope=user_envelope,
                recursion_limit=settings.max_tool_steps,
            ):
                now = loop_time()
                if ev.type == "token":
                    token_buf.append(ev.data.get("text", ""))
                    if now - last_flush > 0.25:
                        await self._flush_tokens(run_id, token_buf)
                        last_flush = now
                elif ev.type == "tool_started":
                    async with session_scope() as db:
                        await _upsert_tool_run(db, run_id, ev.data, started=True)
                        await _emit(
                            db,
                            run_id,
                            "tool_started",
                            {
                                "tool_call_id": ev.data.get("tool_call_id"),
                                "name": ev.data.get("name"),
                                "summary_args": (ev.data.get("args") or "")[:200],
                            },
                        )
                elif ev.type == "tool_finished":
                    async with session_scope() as db:
                        await _upsert_tool_run(db, run_id, ev.data, started=False)
                        await _emit(
                            db,
                            run_id,
                            "tool_finished",
                            {
                                "tool_call_id": ev.data.get("tool_call_id"),
                                "name": ev.data.get("name"),
                                "ok": True,
                                "summary": (ev.data.get("result") or "")[:300],
                            },
                        )
                elif ev.type == "usage":
                    usage_total["input_tokens"] += int(ev.data.get("input_tokens") or 0)
                    usage_total["output_tokens"] += int(ev.data.get("output_tokens") or 0)
                if now - last_lease > 30:
                    last_lease = now
                    with contextlib.suppress(Exception):
                        async with session_scope() as db:
                            await db.execute(
                                sa.text(
                                    "UPDATE runs SET lease_expires_at = now() + interval '"
                                    + str(settings.run_lease_seconds)
                                    + " seconds' WHERE id = :rid"
                                ),
                                {"rid": run_id},
                            )
            finished = True

        try:
            await asyncio.wait_for(consume(), timeout=settings.run_timeout_seconds)
            status_final = "completed"
        except asyncio.TimeoutError:
            await harness.cancel(str(ctx.thread.id))
            status_final = "failed"
            err = f"Vượt thời gian tối đa ({settings.run_timeout_seconds}s) — đã dừng."
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            status_final = "failed"
            err = f"Lỗi harness: {e}"

        if self._cancel_flags.get(run_id, False):
            status_final = "cancelled"

        if token_buf:
            await self._flush_tokens(run_id, token_buf)
        content = await _read_assistant_content(run_id)

        async with session_scope() as db:
            r = await db.execute(sa.select(Run).where(Run.id == run_id))
            run = r.scalar_one()
            r2 = await db.execute(
                sa.select(AssistantMessage)
                .where(AssistantMessage.run_id == run.id, AssistantMessage.role == "assistant")
                .order_by(AssistantMessage.sequence.desc())
                .limit(1)
            )
            am = r2.scalar_one_or_none()
            from ktoxz.serializers import message_dto

            if status_final == "completed":
                if am is not None:
                    am.content = content
                    am.status = "final"
                run.usage = usage_total
                run.status = "completed"
                run.finished_at = utcnow()
                await _emit(
                    db,
                    run.id,
                    "run_completed",
                    {
                        "run_id": run_id,
                        "message": message_dto(am) if am else None,
                        "usage": usage_total,
                    },
                )
                asyncio.create_task(_autotitle_thread(str(run.thread_id)))
            elif status_final == "cancelled":
                if am is not None:
                    am.content = content or ""
                    am.status = "cancelled"
                run.status = "cancelled"
                run.finished_at = utcnow()
                await _emit(db, run.id, "run_cancelled", {"run_id": run_id})
            else:
                if am is not None:
                    am.content = content or ""
                    am.status = "failed"
                run.status = "failed"
                run.error = err or "Run bị lỗi."
                run.finished_at = utcnow()
                await _emit(db, run.id, "run_failed", {"run_id": run_id, "error": run.error})
            await _clear_thread_active(db, run)

    async def _flush_tokens(self, run_id: str, buf: list[str]) -> None:
        if not buf:
            return
        text = "".join(buf)
        buf.clear()
        async with session_scope() as db:
            await _emit(db, run_id, "token_delta", {"text": text})


# ---------------------------------------------------------------------------
# Helpers: event store, tool runs, finalize
# ---------------------------------------------------------------------------


async def _emit(db, run_id: str, event_type: str, payload: dict) -> None:
    r = await db.execute(
        sa.select(sa.func.coalesce(sa.func.max(RunEvent.sequence), 0)).where(RunEvent.run_id == run_id)
    )
    seq = int(r.scalar_one()) + 1
    db.add(RunEvent(run_id=run_id, sequence=seq, type=event_type, payload=payload))
    await db.flush()


async def _upsert_tool_run(db, run_id: str, data: dict, *, started: bool) -> None:
    tcid = data.get("tool_call_id") or secrets.token_hex(8)
    r = await db.execute(sa.select(ToolRun).where(ToolRun.run_id == run_id, ToolRun.tool_call_id == tcid))
    tr = r.scalar_one_or_none()
    if tr is None:
        tr = ToolRun(
            run_id=run_id,
            tool_call_id=tcid,
            tool_name=data.get("name", ""),
            args={"preview": str(data.get("args", ""))[:500]},
            status="running",
        )
        db.add(tr)
    if not started:
        tr.status = "finished"
        tr.result_summary = (data.get("result") or "")[:800]
        tr.finished_at = utcnow()
    await db.flush()


async def _clear_thread_active(db, run: Run) -> None:
    r = await db.execute(sa.select(AssistantThread).where(AssistantThread.id == run.thread_id))
    t = r.scalar_one_or_none()
    if t is not None and t.active_run_id == run.id:
        t.active_run_id = None
        t.updated_at = utcnow()


async def _finalize_failed(db, run_id: str, message: str) -> None:
    r = await db.execute(sa.select(Run).where(Run.id == run_id))
    run = r.scalar_one_or_none()
    if run is None or run.status in ("completed", "cancelled", "failed"):
        return
    run.status = "failed"
    run.error = message
    run.finished_at = utcnow()
    await db.execute(
        sa.update(AssistantMessage)
        .where(AssistantMessage.run_id == run.id, AssistantMessage.role == "assistant")
        .values(status="failed")
    )
    await _emit(db, run.id, "run_failed", {"run_id": run_id, "error": message})
    await _clear_thread_active(db, run)


async def _read_assistant_content(run_id: str) -> str:
    """Dựng lại nội dung đầy đủ từ token events (append-only là nguồn sự thật)."""
    async with session_scope() as db:
        r = await db.execute(
            sa.select(RunEvent.payload)
            .where(RunEvent.run_id == run_id, RunEvent.type == "token_delta")
            .order_by(RunEvent.sequence)
        )
        return "".join((row[0] or {}).get("text", "") for row in r.fetchall())


# ---------------------------------------------------------------------------
# Auto-title sau lượt đầu (bóc ```json fence như đã rút ra ở KAgent)
# ---------------------------------------------------------------------------

DEFAULT_THREAD_TITLE = "Hội thoại mới"

_TITLE_SYSTEM = (
    "Bạn viết tiêu đề ngắn cho một hội thoại với trợ lý AI của nền tảng chấm bài. "
    'Trả về đúng một JSON object dạng {"title": "..."} không kèm gì khác. '
    "Tiêu đề: cùng ngôn ngữ với tin nhắn, tối đa 6 từ, mô tả đúng chủ đề, "
    "không dấu ngoặc kép, không dấu chấm kết, không dùng các từ như Hội thoại, Trò chuyện, Chat."
)


def _clean_title(s: str) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip().strip("\"'`").strip())
    for _ in range(3):
        s = s.rstrip(".…!?").rstrip("\"'` ").rstrip(".…!?")
    return s[:80].strip()


async def _generate_title(seed: str) -> str | None:
    if not seed:
        return None
    from ktoxz.services.model_provider import get_model_provider

    try:
        raw = await get_model_provider().chat(
            [{"role": "system", "content": _TITLE_SYSTEM}, {"role": "user", "content": seed}],
            temperature=0.3,
            max_tokens=48,
            json_mode=True,
        )
        data = None
        try:
            data = json.loads(raw)
        except Exception:  # noqa: BLE001
            m = re.search(r"\{.*\}", raw or "", re.S)
            if m:
                with contextlib.suppress(Exception):
                    data = json.loads(m.group(0))
        if isinstance(data, dict):
            return _clean_title(str(data.get("title", ""))) or None
        cleaned = _clean_title(raw or "")
        if cleaned and len(cleaned) <= 80:
            return cleaned
    except Exception as e:  # noqa: BLE001
        log.info("thread_autotitle_llm_fallback", error=str(e)[:120])
    return _clean_title(seed[:60]) or None


async def _autotitle_thread(thread_id: str) -> None:
    """Fire-and-forget sau run_completed; không ghi đè tên user tự đặt."""
    try:
        async with session_scope() as db:
            r = await db.execute(sa.select(AssistantThread).where(AssistantThread.id == thread_id))
            t = r.scalar_one_or_none()
            if t is None or (t.title or "").strip() != DEFAULT_THREAD_TITLE:
                return
            n = await db.execute(
                sa.select(sa.func.count())
                .select_from(AssistantMessage)
                .where(AssistantMessage.thread_id == t.id, AssistantMessage.role == "user")
            )
            if int(n.scalar_one()) != 1:
                return
            r2 = await db.execute(
                sa.select(AssistantMessage)
                .where(AssistantMessage.thread_id == t.id, AssistantMessage.role == "user")
                .order_by(AssistantMessage.sequence)
                .limit(1)
            )
            first = r2.scalar_one_or_none()
            if first is None:
                return
            seed = (first.content or "").strip()[:600]

        title = await _generate_title(seed)
        if not title:
            return
        async with session_scope() as db:
            r = await db.execute(sa.select(AssistantThread).where(AssistantThread.id == thread_id))
            t = r.scalar_one_or_none()
            if t is None or (t.title or "").strip() != DEFAULT_THREAD_TITLE:
                return
            t.title = title[:200]
        log.info("thread_autotitled", thread=thread_id, title=title)
    except Exception as e:  # noqa: BLE001
        log.warning("thread_autotitle_failed", thread=thread_id, error=str(e)[:160])


# ---------------------------------------------------------------------------
# Recovery + SSE
# ---------------------------------------------------------------------------


async def recover_stale_runs() -> None:
    """Đánh dấu run có lease hết hạn là interrupted (tiến trình chết giữa chừng)."""
    async with session_scope() as db:
        r = await db.execute(
            sa.select(Run).where(
                Run.status == "running",
                Run.lease_expires_at.is_not(None),
                Run.lease_expires_at < datetime.now(timezone.utc),
            )
        )
        stale = r.scalars().all()
        for run in stale:
            run.status = "failed"
            run.error = "Run bị gián đoạn do hệ thống khởi động lại."
            run.finished_at = utcnow()
            await _emit(db, run.id, "run_failed", {"run_id": str(run.id), "error": run.error})
            await db.execute(
                sa.update(AssistantMessage)
                .where(AssistantMessage.run_id == run.id, AssistantMessage.role == "assistant")
                .values(status="failed")
            )
            await _clear_thread_active(db, run)
        if stale:
            log.warning("recovered_stale_runs", count=len(stale))


_executor: RunExecutor | None = None


def get_executor() -> RunExecutor:
    global _executor
    if _executor is None:
        _executor = RunExecutor()
    return _executor


TERMINAL_EVENTS = ("run_completed", "run_failed", "run_cancelled")
TERMINAL_STATUS = ("completed", "failed", "cancelled")


async def sse_stream(run_id: str, after: int) -> AsyncIterator[str]:
    """SSE đọc từ event store bền vững; sống qua reconnect (Last-Event-ID)."""
    settings = get_settings()
    last = after
    last_beat = datetime.now(timezone.utc)
    done = False
    while not done:
        async with session_scope() as db:
            r = await db.execute(
                sa.select(RunEvent)
                .where(RunEvent.run_id == run_id, RunEvent.sequence > last)
                .order_by(RunEvent.sequence)
                .limit(500)
            )
            events = r.scalars().all()
            for ev in events:
                last = ev.sequence
                yield _sse_pack(ev.sequence, ev.type, ev.payload or {})
                if ev.type in TERMINAL_EVENTS:
                    done = True
            if not events:
                r2 = await db.execute(sa.select(Run.status).where(Run.id == run_id))
                st = r2.scalar_one_or_none()
                if st is None:
                    yield _sse_pack(last + 1, "error", {"error": "run not found"})
                    return
                if st in TERMINAL_STATUS:
                    yield _sse_pack(last + 1, "run_failed", {"run_id": run_id, "error": "run_interrupted"})
                    return
                if (datetime.now(timezone.utc) - last_beat).total_seconds() >= settings.sse_heartbeat_seconds:
                    yield _sse_pack(last + 1, "heartbeat", {})
                    last += 1
                    last_beat = datetime.now(timezone.utc)
        if not done:
            await asyncio.sleep(settings.sse_poll_interval_ms / 1000.0)


def _sse_pack(seq: int, event_type: str, payload: dict) -> str:
    return f"id: {seq}\nevent: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
