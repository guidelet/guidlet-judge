"""Submissions (F3): nộp bài, xem kết quả per-test, rejudge (admin)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import Row, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.container import AppContainer
from ktoxz.deps import get_container, get_db
from ktoxz.errors import ApiError
from ktoxz.logging_setup import get_logger
from ktoxz.models import (
    JudgeJob,
    Problem,
    Submission,
    Testcase,
    TestResult,
    User,
    new_id,
    utcnow,
)
from ktoxz.ports import JsonDict
from ktoxz.routers.problems import get_problem
from ktoxz.serializers import submission_dto
from ktoxz.services.auth_service import require_admin, require_user

log = get_logger(__name__)
router = APIRouter(prefix="/api/v1/submissions", tags=["submissions"])


async def _load_row(db: AsyncSession, submission_id: str) -> Row[Submission, str, str] | None:
    r = await db.execute(
        select(Submission, Problem.title, User.username)
        .join(Problem, Problem.id == Submission.problem_id)
        .outerjoin(User, User.id == Submission.user_id)
        .where(Submission.id == submission_id)
    )
    return r.first()


async def _load_tests(db: AsyncSession, submission_id: str) -> list[TestResult]:
    r = await db.execute(
        select(TestResult).where(TestResult.submission_id == submission_id).order_by(TestResult.ordinal)
    )
    return list(r.scalars().all())


async def _submission_response(
    db: AsyncSession, submission_id: str, *, include_source: bool = False
) -> JsonDict:
    row = await _load_row(db, submission_id)
    if row is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy submission", 404)
    submission, problem_title, username = row
    tests = await _load_tests(db, submission_id)
    return submission_dto(
        submission,
        tests,
        problem_title=problem_title,
        username=username,
        include_source=include_source,
    )


class SubmitBody(BaseModel):
    problemId: str = Field(min_length=1, max_length=80)
    source: str = Field(min_length=1)
    language: str = Field(min_length=1, max_length=32)


@router.post("", status_code=202)
async def create_submission(
    body: SubmitBody,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
    container: AppContainer = Depends(get_container),
) -> JsonDict:
    settings = container.settings
    if len(body.source.encode("utf-8")) > settings.max_source_bytes:
        raise ApiError("VALIDATION_ERROR", "source vượt quá giới hạn", 400)
    problem = await get_problem(db, body.problemId)
    if problem is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy bài toán", 404)
    allowed = problem.allowed_languages or []
    if allowed and body.language not in allowed:
        raise ApiError("LANGUAGE_NOT_ALLOWED", "Ngôn ngữ không được phép cho bài này", 400)
    count = await db.execute(
        select(func.count()).select_from(Testcase).where(Testcase.problem_id == problem.id)
    )
    if int(count.scalar_one()) == 0:
        raise ApiError("NO_TESTCASES", "Bài toán chưa có testcase", 400)

    submission = Submission(
        id=new_id("sub"),
        user_id=user.id,
        problem_id=problem.id,
        language=body.language,
        source=body.source,
        status="QUEUED",
    )
    db.add(submission)
    await db.flush()
    db.add(JudgeJob(id=new_id("job"), submission_id=submission.id, status="QUEUED"))
    await db.commit()
    return {"submission": await _submission_response(db, submission.id)}


@router.get("")
async def list_submissions(
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    query = (
        select(Submission, Problem.title, User.username)
        .join(Problem, Problem.id == Submission.problem_id)
        .join(User, User.id == Submission.user_id)
        .order_by(Submission.created_at.desc())
        .limit(limit)
    )
    if user.role != "ADMIN":
        query = query.where(Submission.user_id == user.id)
    out = []
    for submission, problem_title, username in (await db.execute(query)).fetchall():
        tests = await _load_tests(db, submission.id)
        out.append(submission_dto(submission, tests, problem_title=problem_title, username=username))
    return {"submissions": out}


@router.get("/{submission_id}")
async def get_submission_detail(
    submission_id: str,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    row = await _load_row(db, submission_id)
    if row is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy submission", 404)
    submission = row[0]
    if user.role != "ADMIN" and submission.user_id != user.id:
        raise ApiError("FORBIDDEN", "Bạn không có quyền xem submission này", 403)
    return {"submission": await _submission_response(db, submission_id, include_source=True)}


@router.post("/{submission_id}/rejudge", status_code=202)
async def rejudge_submission(
    submission_id: str,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    r = await db.execute(select(Submission).where(Submission.id == submission_id))
    submission = r.scalar_one_or_none()
    if submission is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy submission", 404)
    submission.status = "QUEUED"
    submission.verdict = None
    submission.compile_output = None
    submission.started_at = None
    submission.completed_at = None
    submission.score = 0
    job_row = await db.execute(select(JudgeJob).where(JudgeJob.submission_id == submission.id))
    job = job_row.scalar_one_or_none()
    if job is None:
        job = JudgeJob(id=new_id("job"), submission_id=submission.id)
        db.add(job)
    job.status = "QUEUED"
    job.lease_owner = None
    job.lease_until = None
    job.last_error = None
    job.updated_at = utcnow()
    await db.commit()
    log.info("rejudge_queued", submission=submission.id, admin=admin.id)
    return {"submission": await _submission_response(db, submission_id)}
