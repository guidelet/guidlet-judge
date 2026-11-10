"""Kho sự kiện run (append-only) và luồng SSE đọc từ kho đó.

Sự kiện được ghi vào run_events TRƯỚC khi client quan sát được; SSE đọc lịch sử
rồi poll, nên client ngắt kết nối hay reconnect (Last-Event-ID) không làm mất sự kiện.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.adapters.database import Database
from ktoxz.models import AssistantMessage, AssistantThread, Run, RunEvent, ToolRun, utcnow
from ktoxz.ports import JsonDict

TERMINAL_EVENTS = ("run_completed", "run_failed", "run_cancelled")
TERMINAL_STATUS = ("completed", "failed", "cancelled")


async def emit(db: AsyncSession, run_id: str, event_type: str, payload: JsonDict) -> None:
    """Thêm một sự kiện với sequence kế tiếp của run."""
    r = await db.execute(
        sa.select(sa.func.coalesce(sa.func.max(RunEvent.sequence), 0)).where(RunEvent.run_id == run_id)
    )
    seq = int(r.scalar_one()) + 1
    db.add(RunEvent(run_id=run_id, sequence=seq, type=event_type, payload=payload))
    await db.flush()


async def upsert_tool_run(db: AsyncSession, run_id: str, data: JsonDict, *, started: bool) -> None:
    """Tạo bản ghi tool run khi bắt đầu, cập nhật kết quả khi kết thúc."""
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


async def clear_thread_active(db: AsyncSession, run: Run) -> None:
    r = await db.execute(sa.select(AssistantThread).where(AssistantThread.id == run.thread_id))
    t = r.scalar_one_or_none()
    if t is not None and t.active_run_id == run.id:
        t.active_run_id = None
        t.updated_at = utcnow()


async def mark_run_failed(db: AsyncSession, run: Run, message: str) -> None:
    """Chốt run ở trạng thái failed, đánh dấu message assistant failed, phát run_failed."""
    run.status = "failed"
    run.error = message
    run.finished_at = utcnow()
    await db.execute(
        sa.update(AssistantMessage)
        .where(AssistantMessage.run_id == run.id, AssistantMessage.role == "assistant")
        .values(status="failed")
    )
    await emit(db, run.id, "run_failed", {"run_id": str(run.id), "error": message})
    await clear_thread_active(db, run)


async def finalize_failed(db: AsyncSession, run_id: str, message: str) -> None:
    """Như `mark_run_failed` nhưng bỏ qua run đã ở trạng thái cuối."""
    r = await db.execute(sa.select(Run).where(Run.id == run_id))
    run = r.scalar_one_or_none()
    if run is None or run.status in TERMINAL_STATUS:
        return
    await mark_run_failed(db, run, message)


async def read_assistant_content(database: Database, run_id: str) -> str:
    """Dựng lại nội dung đầy đủ từ token events (append-only là nguồn sự thật)."""
    async with database.session_scope() as db:
        r = await db.execute(
            sa.select(RunEvent.payload)
            .where(RunEvent.run_id == run_id, RunEvent.type == "token_delta")
            .order_by(RunEvent.sequence)
        )
        return "".join((row[0] or {}).get("text", "") for row in r.fetchall())


@dataclass(frozen=True)
class SseSettings:
    poll_interval_ms: int
    heartbeat_seconds: int


async def sse_stream(
    database: Database, settings: SseSettings, run_id: str, after: int
) -> AsyncIterator[str]:
    """Phát sự kiện sau sequence `after` cho tới sự kiện kết thúc; heartbeat khi rảnh."""
    last = after
    last_beat = datetime.now(UTC)
    done = False
    while not done:
        async with database.session_scope() as db:
            r = await db.execute(
                sa.select(RunEvent)
                .where(RunEvent.run_id == run_id, RunEvent.sequence > last)
                .order_by(RunEvent.sequence)
                .limit(500)
            )
            events = r.scalars().all()
            for ev in events:
                last = ev.sequence
                yield sse_pack(ev.sequence, ev.type, ev.payload or {})
                if ev.type in TERMINAL_EVENTS:
                    done = True
            if not events:
                r2 = await db.execute(sa.select(Run.status).where(Run.id == run_id))
                st = r2.scalar_one_or_none()
                if st is None:
                    yield sse_pack(last + 1, "error", {"error": "run not found"})
                    return
                if st in TERMINAL_STATUS:
                    yield sse_pack(last + 1, "run_failed", {"run_id": run_id, "error": "run_interrupted"})
                    return
                if (datetime.now(UTC) - last_beat).total_seconds() >= settings.heartbeat_seconds:
                    yield sse_pack(last + 1, "heartbeat", {})
                    last += 1
                    last_beat = datetime.now(UTC)
        if not done:
            await asyncio.sleep(settings.poll_interval_ms / 1000.0)


def sse_pack(seq: int, event_type: str, payload: dict[str, Any]) -> str:
    return f"id: {seq}\nevent: {event_type}\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"
