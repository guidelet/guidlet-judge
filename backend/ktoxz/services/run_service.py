"""Điều phối lượt chạy assistant (F6): tạo run → chạy agent → ghi event store → SSE.

Một run active mỗi thread. Client ngắt kết nối không hủy run; hủy đi qua
`RunExecutor.request_cancel`.
"""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import AsyncIterator, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import sqlalchemy as sa
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.adapters.database import Database
from ktoxz.config import Settings
from ktoxz.domain.lifecycle import JobLifecycle
from ktoxz.domain.scope import RunScope
from ktoxz.errors import AgentRuntimeError, ApiError
from ktoxz.logging_setup import get_logger
from ktoxz.models import AssistantMessage, AssistantThread, Run, User, utcnow
from ktoxz.ports import AgentRuntime, ChatModel, JsonDict
from ktoxz.serializers import message_dto
from ktoxz.services.run_events import (
    SseSettings,
    clear_thread_active,
    emit,
    finalize_failed,
    mark_run_failed,
    read_assistant_content,
    sse_stream,
    upsert_tool_run,
)
from ktoxz.services.thread_titler import ThreadTitler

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
USER_HINT = "\n\n(Gợi ý: dùng công cụ khi cần dữ liệu hệ thống; trả lời tự nhiên với người dùng.)"
MAX_MESSAGE_CHARS = 32_000
HISTORY_TURNS = 6
TOKEN_FLUSH_SECONDS = 0.25
LEASE_RENEW_SECONDS = 30


@dataclass(frozen=True)
class RunSettings:
    max_tool_steps: int
    run_timeout_seconds: int
    run_lease_seconds: int
    sse: SseSettings

    @classmethod
    def from_settings(cls, s: Settings) -> RunSettings:
        return cls(
            max_tool_steps=s.max_tool_steps,
            run_timeout_seconds=s.run_timeout_seconds,
            run_lease_seconds=s.run_lease_seconds,
            sse=SseSettings(
                poll_interval_ms=s.sse_poll_interval_ms, heartbeat_seconds=s.sse_heartbeat_seconds
            ),
        )


# ---------------------------------------------------------------------------
# Tạo message + run
# ---------------------------------------------------------------------------


async def next_message_seq(db: AsyncSession, thread_id: str) -> int:
    r = await db.execute(
        sa.select(sa.func.max(AssistantMessage.sequence)).where(AssistantMessage.thread_id == thread_id)
    )
    return int(r.scalar_one() or 0) + 1


async def create_user_message_run(
    db: AsyncSession,
    *,
    thread: AssistantThread,
    user_id: str,
    is_admin: bool,
    content: str,
) -> tuple[AssistantMessage, Run]:
    """Ghi tin nhắn người dùng và tạo run `queued` cho lượt đó.

    Raises:
        ApiError: nội dung rỗng/quá dài (400), hoặc thread đang có run chạy (409).
    """
    content = (content or "").strip()
    if not content:
        raise ApiError("validation", "Nội dung tin nhắn trống", 400)
    if len(content) > MAX_MESSAGE_CHARS:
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
    run = Run(thread_id=thread.id, request_key=secrets.token_hex(16), status="queued")
    db.add(run)
    await db.flush()
    thread.active_run_id = run.id
    thread.updated_at = utcnow()
    await db.flush()
    return user_msg, run


async def gather_history(db: AsyncSession, thread_id: str, limit: int = 8) -> list[dict[str, str]]:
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
# Vòng đời một run (Template Method qua JobLifecycle)
# ---------------------------------------------------------------------------


@dataclass
class RunContext:
    run_id: str
    thread_id: str
    thread_user_id: str


@dataclass
class StreamResult:
    status: str  # completed | cancelled | failed
    error: str | None
    content: str
    usage: dict[str, int] = field(default_factory=dict)


class AssistantRun(JobLifecycle[RunContext, StreamResult]):
    """Một lượt chạy: claim (đặt running) → stream agent → chốt completed/cancelled/failed."""

    def __init__(self, executor: RunExecutor, run_id: str) -> None:
        self._ex = executor
        self._db = executor.database
        self._run_id = run_id

    def describe(self, job: RunContext) -> str:
        return f"run={job.run_id}"

    async def claim(self) -> RunContext | None:
        try:
            return await self._start()
        except SQLAlchemyError as e:
            log.error("run_start_failed", run_id=self._run_id, error=str(e)[:400])
            await self._finalize_system_error(e)
            return None

    async def _start(self) -> RunContext | None:
        settings = self._ex.settings
        async with self._db.session_scope() as db:
            r = await db.execute(sa.select(Run).where(Run.id == self._run_id))
            run = r.scalar_one_or_none()
            if run is None or run.status == "cancelled":
                return None
            t = await db.execute(sa.select(AssistantThread).where(AssistantThread.id == run.thread_id))
            thread = t.scalar_one()
            # message assistant placeholder cho lượt này
            m = await db.execute(
                sa.select(AssistantMessage)
                .where(AssistantMessage.run_id == run.id, AssistantMessage.role == "assistant")
                .order_by(AssistantMessage.sequence.desc())
                .limit(1)
            )
            am = m.scalar_one_or_none()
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
            await emit(db, run.id, "run_started", {"run_id": self._run_id, "assistant_message_id": am.id})
            await emit(db, run.id, "status_changed", {"status": "running"})
            return RunContext(
                run_id=self._run_id, thread_id=str(thread.id), thread_user_id=str(thread.user_id)
            )

    async def _prompt_inputs(self, ctx: RunContext) -> tuple[RunScope, list[dict[str, str]], str]:
        async with self._db.session_scope() as db:
            u = await db.execute(
                sa.select(AssistantMessage)
                .where(AssistantMessage.thread_id == ctx.thread_id, AssistantMessage.role == "user")
                .order_by(AssistantMessage.sequence.desc())
                .limit(1)
            )
            user_msg = u.scalar_one_or_none()
            user_text = user_msg.content if user_msg else ""
            role = (
                await db.execute(sa.select(User.role).where(User.id == ctx.thread_user_id))
            ).scalar_one_or_none()
            history = await gather_history(db, ctx.thread_id, limit=HISTORY_TURNS)
        # bỏ message user cuối (chính là input của lượt này) khỏi history
        history = [m for m in history if not (m["role"] == "user" and m["content"] == user_text)]
        scope = RunScope(
            run_id=ctx.run_id,
            user_id=ctx.thread_user_id,
            thread_id=ctx.thread_id,
            is_admin=role == "ADMIN",
        )
        return scope, history, f"{user_text}{USER_HINT}"

    async def execute(self, job: RunContext) -> StreamResult:
        settings = self._ex.settings
        scope, history, user_envelope = await self._prompt_inputs(job)
        token_buf: list[str] = []
        usage = {"input_tokens": 0, "output_tokens": 0}

        async def consume() -> None:
            loop_time = asyncio.get_running_loop().time
            last_flush = loop_time()
            last_lease = 0.0
            async for ev in self._ex.agent.stream(
                scope=scope,
                system_prompt=SYSTEM_PROMPT,
                history=history,
                user_envelope=user_envelope,
                recursion_limit=settings.max_tool_steps,
            ):
                now = loop_time()
                if ev.type == "token":
                    token_buf.append(ev.data.get("text", ""))
                    if now - last_flush > TOKEN_FLUSH_SECONDS:
                        await self._flush_tokens(token_buf)
                        last_flush = now
                elif ev.type in ("tool_started", "tool_finished"):
                    await self._record_tool_event(ev.type, ev.data)
                elif ev.type == "usage":
                    usage["input_tokens"] += int(ev.data.get("input_tokens") or 0)
                    usage["output_tokens"] += int(ev.data.get("output_tokens") or 0)
                if now - last_lease > LEASE_RENEW_SECONDS:
                    last_lease = now
                    await self._renew_lease()

        status, error = "completed", None
        try:
            await asyncio.wait_for(consume(), timeout=settings.run_timeout_seconds)
        except TimeoutError:
            await self._ex.agent.cancel(job.thread_id)
            status = "failed"
            error = f"Vượt thời gian tối đa ({settings.run_timeout_seconds}s) — đã dừng."
        except AgentRuntimeError as e:
            log.error("agent_runtime_error", run_id=job.run_id, error=str(e)[:400])
            status = "failed"
            error = str(e)
        except Exception as e:  # noqa: BLE001 - lỗi bất kỳ từ agent runtime bên thứ ba: ghi thành run failed cho người dùng thấy, đã log
            log.error("agent_stream_failed", run_id=job.run_id, error=str(e)[:400])
            status = "failed"
            error = f"Lỗi harness: {e}"

        if self._ex.is_cancel_requested(job.run_id):
            status = "cancelled"
        if token_buf:
            await self._flush_tokens(token_buf)
        content = await read_assistant_content(self._db, job.run_id)
        return StreamResult(status=status, error=error, content=content, usage=usage)

    async def on_success(self, job: RunContext, result: StreamResult) -> None:
        async with self._db.session_scope() as db:
            r = await db.execute(sa.select(Run).where(Run.id == job.run_id))
            run = r.scalar_one()
            m = await db.execute(
                sa.select(AssistantMessage)
                .where(AssistantMessage.run_id == run.id, AssistantMessage.role == "assistant")
                .order_by(AssistantMessage.sequence.desc())
                .limit(1)
            )
            am = m.scalar_one_or_none()
            if result.status == "completed":
                if am is not None:
                    am.content = result.content
                    am.status = "final"
                run.usage = result.usage
                run.status = "completed"
                run.finished_at = utcnow()
                await emit(
                    db,
                    run.id,
                    "run_completed",
                    {
                        "run_id": job.run_id,
                        "message": message_dto(am) if am else None,
                        "usage": result.usage,
                    },
                )
                self._ex.spawn_background(self._ex.titler.autotitle(job.thread_id))
            elif result.status == "cancelled":
                if am is not None:
                    am.content = result.content or ""
                    am.status = "cancelled"
                run.status = "cancelled"
                run.finished_at = utcnow()
                await emit(db, run.id, "run_cancelled", {"run_id": job.run_id})
            else:
                if am is not None:
                    am.content = result.content or ""
                    am.status = "failed"
                run.status = "failed"
                run.error = result.error or "Run bị lỗi."
                run.finished_at = utcnow()
                await emit(db, run.id, "run_failed", {"run_id": job.run_id, "error": run.error})
            await clear_thread_active(db, run)

    async def on_failure(self, job: RunContext, exc: Exception) -> None:
        await self._finalize_system_error(exc)

    async def _finalize_system_error(self, exc: Exception) -> None:
        try:
            async with self._db.session_scope() as db:
                await finalize_failed(db, self._run_id, f"Lỗi hệ thống: {exc}")
        except SQLAlchemyError as e:
            # DB không ghi được thì recover_stale_runs sẽ chốt run khi lease hết hạn
            log.error("run_finalize_failed", run_id=self._run_id, error=str(e)[:400])

    async def _flush_tokens(self, buf: list[str]) -> None:
        if not buf:
            return
        text = "".join(buf)
        buf.clear()
        async with self._db.session_scope() as db:
            await emit(db, self._run_id, "token_delta", {"text": text})

    async def _record_tool_event(self, event_type: str, data: JsonDict) -> None:
        started = event_type == "tool_started"
        payload: dict[str, object]
        if started:
            payload = {
                "tool_call_id": data.get("tool_call_id"),
                "name": data.get("name"),
                "summary_args": (data.get("args") or "")[:200],
            }
        else:
            payload = {
                "tool_call_id": data.get("tool_call_id"),
                "name": data.get("name"),
                "ok": True,
                "summary": (data.get("result") or "")[:300],
            }
        async with self._db.session_scope() as db:
            await upsert_tool_run(db, self._run_id, data, started=started)
            await emit(db, self._run_id, event_type, payload)

    async def _renew_lease(self) -> None:
        try:
            async with self._db.session_scope() as db:
                await db.execute(
                    sa.update(Run)
                    .where(Run.id == self._run_id)
                    .values(
                        lease_expires_at=utcnow() + timedelta(seconds=self._ex.settings.run_lease_seconds)
                    )
                )
        except SQLAlchemyError as e:
            # lỡ một lần gia hạn chưa làm run hỏng; lần sau thử lại
            log.warning("run_lease_renew_failed", run_id=self._run_id, error=str(e)[:200])


# ---------------------------------------------------------------------------
# Executor: sở hữu task chạy trong tiến trình
# ---------------------------------------------------------------------------


class RunExecutor:
    """Chạy run trong task nền của tiến trình API.

    Args:
        database: Kết nối DB.
        agent: Agent runtime (test thay bằng fake cùng port).
        chat_model: Model phụ trợ để đặt tiêu đề.
        settings: Giới hạn thời gian, số bước, lease, SSE.
    """

    def __init__(
        self, database: Database, agent: AgentRuntime, chat_model: ChatModel, settings: RunSettings
    ) -> None:
        self.database = database
        self.agent = agent
        self.settings = settings
        self.titler = ThreadTitler(database, chat_model)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._background: set[asyncio.Task[None]] = set()
        self._cancel_flags: set[str] = set()

    def launch(self, run_id: str) -> None:
        """Bắt đầu chạy run nếu chưa chạy."""
        if run_id in self._tasks and not self._tasks[run_id].done():
            return
        self._tasks[run_id] = asyncio.create_task(self._run(run_id), name=f"run-{run_id}")

    def is_cancel_requested(self, run_id: str) -> bool:
        return run_id in self._cancel_flags

    # Any: tham số yield/send của coroutine không dùng tới, chỉ cần kết quả None.
    def spawn_background(self, coro: Coroutine[Any, Any, None]) -> None:
        """Chạy việc phụ (đặt tiêu đề) mà không chặn run; giữ tham chiếu để task không bị GC."""
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def _run(self, run_id: str) -> None:
        try:
            await AssistantRun(self, run_id).run_once()
        except asyncio.CancelledError:
            log.info("run_task_cancelled", run_id=run_id)
        finally:
            self._tasks.pop(run_id, None)
            self._cancel_flags.discard(run_id)

    async def request_cancel(self, run_id: str) -> None:
        """Đánh dấu hủy; run còn queued thì chốt cancelled ngay, run đang chạy thì báo agent dừng."""
        self._cancel_flags.add(run_id)
        thread_id: str | None = None
        async with self.database.session_scope() as db:
            r = await db.execute(sa.select(Run).where(Run.id == run_id))
            run = r.scalar_one_or_none()
            if run is None:
                return
            run.cancel_requested = True
            if run.status == "queued":
                run.status = "cancelled"
                run.finished_at = utcnow()
                await emit(db, run.id, "run_cancelled", {"run_id": run_id})
                await clear_thread_active(db, run)
            thread_id = run.thread_id
        if thread_id:
            await self.agent.cancel(thread_id)

    def sse(self, run_id: str, after: int) -> AsyncIterator[str]:
        return sse_stream(self.database, self.settings.sse, run_id, after)

    async def recover_stale_runs(self) -> None:
        """Đánh dấu run có lease hết hạn là failed (tiến trình chết giữa chừng)."""
        async with self.database.session_scope() as db:
            r = await db.execute(
                sa.select(Run).where(
                    Run.status == "running",
                    Run.lease_expires_at.is_not(None),
                    Run.lease_expires_at < datetime.now(UTC),
                )
            )
            stale = r.scalars().all()
            for run in stale:
                await mark_run_failed(db, run, "Run bị gián đoạn do hệ thống khởi động lại.")
            if stale:
                log.warning("recovered_stale_runs", count=len(stale))

    async def shutdown(self) -> None:
        for task in [*self._tasks.values(), *self._background]:
            task.cancel()
