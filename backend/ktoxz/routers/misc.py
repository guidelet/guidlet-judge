"""Ops (F7): healthz, ready, catalog ngôn ngữ."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from ktoxz.db import get_engine
from ktoxz.logging_setup import get_logger
from ktoxz.services.judge_client import JudgeUnavailable, get_judge_client
from ktoxz.services.model_provider import get_model_provider

log = get_logger(__name__)
router = APIRouter(tags=["ops"])


@router.get("/healthz")
async def healthz():
    return {"service": "ktoxzjudge-backend", "status": "ok"}


@router.get("/api/ready")
async def ready():
    """Trạng thái deps: db (bắt buộc), ollama + testgen (tùy chọn, có thể muộn)."""
    checks: dict[str, bool | str] = {}
    try:
        async with get_engine().connect() as conn:
            await conn.execute(text("SELECT 1"))
        checks["database"] = True
    except Exception as e:  # noqa: BLE001
        checks["database"] = str(e)[:160]
    try:
        checks["ollama"] = await get_model_provider().check()
    except Exception as e:  # noqa: BLE001
        checks["ollama"] = str(e)[:160]
    try:
        await get_judge_client().languages()
        checks["testgen"] = True
    except JudgeUnavailable as e:
        checks["testgen"] = str(e)[:160]

    ready = checks.get("database") is True
    return {"ready": ready, "checks": checks}


@router.get("/api/v1/languages")
async def languages():
    from ktoxz.services.auth_service import ApiError

    try:
        rows = await get_judge_client().languages()
    except JudgeUnavailable:
        raise ApiError("JUDGE_UNAVAILABLE", "Không tải được ngôn ngữ từ TestcaseGenerator", 503) from None
    return {"languages": rows}
