"""Assistant API (F6): threads, messages, runs, SSE events."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.deps import get_container, get_db
from ktoxz.errors import ApiError
from ktoxz.models import AssistantMessage, AssistantThread, Run, ToolRun, User
from ktoxz.ports import JsonDict
from ktoxz.serializers import message_dto, run_dto, thread_dto, tool_run_dto
from ktoxz.services.auth_service import require_csrf
from ktoxz.services.run_service import RunExecutor, create_user_message_run

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"])


def get_executor(request: Request) -> RunExecutor:
    return get_container(request).executor


async def _owned_thread(thread_id: str, user: User, db: AsyncSession) -> AssistantThread:
    r = await db.execute(
        select(AssistantThread).where(AssistantThread.id == thread_id, AssistantThread.user_id == user.id)
    )
    thread = r.scalar_one_or_none()
    if thread is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy hội thoại", 404)
    return thread


async def _owned_run(run_id: str, user: User, db: AsyncSession) -> Run:
    r = await db.execute(
        select(Run)
        .join(AssistantThread, AssistantThread.id == Run.thread_id)
        .where(Run.id == run_id, AssistantThread.user_id == user.id)
    )
    run = r.scalar_one_or_none()
    if run is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy run", 404)
    return run


class CreateThreadBody(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class SendMessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=32_000)


@router.get("/threads")
async def list_threads(
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    r = await db.execute(
        select(AssistantThread)
        .where(AssistantThread.user_id == user.id)
        .order_by(AssistantThread.updated_at.desc())
        .limit(100)
    )
    return {"threads": [thread_dto(t) for t in r.scalars().all()]}


@router.post("/threads", status_code=201)
async def create_thread(
    body: CreateThreadBody,
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    thread = AssistantThread(
        user_id=user.id,
        title=(body.title or "").strip() or "Hội thoại mới",
    )
    db.add(thread)
    await db.commit()
    return {"thread": thread_dto(thread)}


@router.get("/threads/{thread_id}")
async def get_thread_detail(
    thread_id: str,
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    thread = await _owned_thread(thread_id, user, db)
    r = await db.execute(
        select(AssistantMessage)
        .where(AssistantMessage.thread_id == thread.id)
        .order_by(AssistantMessage.sequence)
    )
    messages = [message_dto(m) for m in r.scalars().all()]
    active_run = None
    if thread.active_run_id:
        run_row = await db.execute(select(Run).where(Run.id == thread.active_run_id))
        run = run_row.scalar_one_or_none()
        active_run = run_dto(run) if run else None
    return {"thread": thread_dto(thread), "messages": messages, "activeRun": active_run}


@router.delete("/threads/{thread_id}")
async def delete_thread(
    thread_id: str,
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    thread = await _owned_thread(thread_id, user, db)
    await db.delete(thread)
    await db.commit()
    return {"deleted": True}


@router.post("/threads/{thread_id}/messages", status_code=202)
async def send_message(
    thread_id: str,
    body: SendMessageBody,
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
    executor: RunExecutor = Depends(get_executor),
) -> JsonDict:
    thread = await _owned_thread(thread_id, user, db)
    message, run = await create_user_message_run(
        db,
        thread=thread,
        user_id=user.id,
        is_admin=user.role == "ADMIN",
        content=body.content,
    )
    await db.commit()
    executor.launch(run.id)
    return {"message": message_dto(message), "run": run_dto(run)}


@router.get("/runs/{run_id}")
async def get_run_detail(
    run_id: str,
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    run = await _owned_run(run_id, user, db)
    r = await db.execute(select(ToolRun).where(ToolRun.run_id == run.id).order_by(ToolRun.started_at))
    tools = [tool_run_dto(t) for t in r.scalars().all()]
    msg_row = await db.execute(
        select(AssistantMessage)
        .where(AssistantMessage.run_id == run.id, AssistantMessage.role == "assistant")
        .order_by(AssistantMessage.sequence.desc())
        .limit(1)
    )
    am = msg_row.scalar_one_or_none()
    return {
        "run": run_dto(run),
        "toolActivity": tools,
        "assistantMessage": message_dto(am) if am else None,
    }


@router.post("/runs/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
    executor: RunExecutor = Depends(get_executor),
) -> JsonDict:
    run = await _owned_run(run_id, user, db)
    if run.status in ("completed", "failed", "cancelled"):
        return {"run": run_dto(run)}
    await executor.request_cancel(run.id)
    await db.commit()
    r = await db.execute(select(Run).where(Run.id == run.id))
    return {"run": run_dto(r.scalar_one())}


@router.get("/runs/{run_id}/events")
async def run_events(
    run_id: str,
    request: Request,
    after: int | None = None,
    user: User = Depends(require_csrf),
    db: AsyncSession = Depends(get_db),
    executor: RunExecutor = Depends(get_executor),
) -> StreamingResponse:
    """SSE từ event store; hỗ trợ Last-Event-ID / ?after."""
    await _owned_run(run_id, user, db)  # phân quyền
    last_event_id = request.headers.get("last-event-id")
    cursor = after if after is not None else (int(last_event_id) if last_event_id else 0)

    return StreamingResponse(
        executor.sse(run_id, cursor),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
