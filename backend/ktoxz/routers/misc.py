"""Ops (F7): healthz, ready, catalog ngôn ngữ."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from ktoxz.container import AppContainer
from ktoxz.deps import get_container
from ktoxz.errors import ApiError, JudgeUnavailable
from ktoxz.logging_setup import get_logger

log = get_logger(__name__)
router = APIRouter(tags=["ops"])


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"service": "ktoxzjudge-backend", "status": "ok"}


@router.get("/api/ready")
async def ready(container: AppContainer = Depends(get_container)) -> dict[str, object]:
    """Trạng thái deps: db (bắt buộc), llm + testgen (tùy chọn, có thể muộn)."""
    checks: dict[str, object] = {}
    try:
        async with container.database.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = True
    except (SQLAlchemyError, OSError) as e:
        checks["database"] = str(e)[:160]
    llm_ok = await container.chat_model.check()
    checks["llm"] = {
        "ready": llm_ok,
        "provider": container.settings.llm_provider,
        "model": container.settings.llm_model,
    }
    # Giữ khóa `ollama` để tương thích ngược với caller cũ.
    checks["ollama"] = llm_ok
    try:
        await container.judge.languages()
        checks["testgen"] = True
    except JudgeUnavailable as e:
        checks["testgen"] = str(e)[:160]

    ready = checks.get("database") is True
    return {"ready": ready, "checks": checks}


@router.get("/api/v1/languages")
async def languages(container: AppContainer = Depends(get_container)) -> dict[str, object]:
    try:
        rows = await container.judge.languages()
    except JudgeUnavailable:
        raise ApiError("JUDGE_UNAVAILABLE", "Không tải được ngôn ngữ từ TestcaseGenerator", 503) from None
    return {"languages": rows}
