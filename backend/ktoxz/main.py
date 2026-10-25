"""KtoxzJudge v2 FastAPI application."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ktoxz.config import get_settings
from ktoxz.db import dispose_engine
from ktoxz.logging_setup import get_logger, setup_logging

log = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    s = get_settings()
    from ktoxz.db import get_engine
    from ktoxz.models import Base
    from ktoxz.seed import run_seed
    from ktoxz.services.run_service import recover_stale_runs

    async with get_engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await run_seed()
    import contextlib

    with contextlib.suppress(Exception):
        await recover_stale_runs()
    log.info("api_started", env=s.app_env, model=s.chat_model, db=s.database_url.split("@")[-1])
    yield
    from ktoxz.services.harness_service import get_harness_service
    from ktoxz.services.model_provider import get_model_provider

    with contextlib.suppress(Exception):
        await get_harness_service().close()
    with contextlib.suppress(Exception):
        await get_model_provider().close()
    await dispose_engine()
    log.info("api_stopped")


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="KtoxzJudge API", version="2.0.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.web_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        import structlog

        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id, path=request.url.path)
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        return response

    from ktoxz.services.auth_service import ApiError

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.error_code, "message": exc.error_message}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Dữ liệu không hợp lệ",
                    "details": str(exc.errors()[:3]),
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception):
        log.error("unhandled_error", path=request.url.path, error=str(exc))
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal", "message": "Lỗi máy chủ nội bộ"}},
        )

    from ktoxz.routers import (
        admin,
        assistant,
        auth,
        misc,
        problems,
        queue,
        submissions,
        users,
    )

    app.include_router(misc.router)
    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(problems.router)
    app.include_router(problems.testcase_router)
    app.include_router(submissions.router)
    app.include_router(queue.router)
    app.include_router(admin.router)
    app.include_router(assistant.router)
    return app


app = create_app()
