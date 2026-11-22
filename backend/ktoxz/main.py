"""KtoxzJudge v2 FastAPI application."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from ktoxz.config import get_settings
from ktoxz.container import AppContainer, build_app_container
from ktoxz.errors import ApiError
from ktoxz.logging_setup import get_logger, setup_logging
from ktoxz.models import Base
from ktoxz.seed import run_seed

log = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_logging()
    container: AppContainer = app.state.container
    s = container.settings
    # Chưa có migration: lược đồ tạo bằng create_all như trước (xem docs/REFACTOR-PLAN.md mục 3.1).
    async with container.database.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await run_seed(container.database, s)
    try:
        await container.executor.recover_stale_runs()
    except SQLAlchemyError as e:
        # không chặn khởi động; run treo sẽ được chốt ở lần khởi động sau
        log.error("recover_stale_runs_failed", error=str(e)[:400])
    log.info(
        "api_started",
        env=s.app_env,
        llm_provider=s.llm_provider,
        model=s.llm_model,
        db=s.database_url.split("@")[-1],
    )
    yield
    await container.aclose()
    log.info("api_stopped")


def create_app(container: AppContainer | None = None) -> FastAPI:
    """Dựng ứng dụng FastAPI.

    Args:
        container: Phụ thuộc đã dựng sẵn (test truyền vào); None thì dựng từ cấu hình môi trường.
    """
    container = container or build_app_container(get_settings())
    s = container.settings
    app = FastAPI(title="KtoxzJudge API", version="2.0.0", lifespan=lifespan)
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.web_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id, path=request.url.path)
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        return response

    @app.exception_handler(ApiError)
    async def api_error_handler(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.error_code, "message": exc.error_message}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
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
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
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
