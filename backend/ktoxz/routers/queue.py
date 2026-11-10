"""Queue (F4): các submission đang chờ/đang chấm."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.deps import get_db
from ktoxz.models import Problem, Submission, TestResult, User
from ktoxz.ports import JsonDict
from ktoxz.serializers import submission_dto
from ktoxz.services.auth_service import require_user

router = APIRouter(prefix="/api/v1/queue", tags=["queue"])

IN_FLIGHT = ("QUEUED", "COMPILING", "RUNNING")


@router.get("")
async def queue_status(
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    query = (
        select(Submission, Problem.title, User.username)
        .join(Problem, Problem.id == Submission.problem_id)
        .join(User, User.id == Submission.user_id)
        .where(Submission.status.in_(IN_FLIGHT))
        .order_by(Submission.created_at)
    )
    if user.role != "ADMIN":
        query = query.where(Submission.user_id == user.id)
    out = []
    for submission, problem_title, username in (await db.execute(query)).fetchall():
        tests = await db.execute(
            select(TestResult).where(TestResult.submission_id == submission.id).order_by(TestResult.ordinal)
        )
        out.append(
            submission_dto(
                submission,
                list(tests.scalars().all()),
                problem_title=problem_title,
                username=username,
            )
        )
    return {"submissions": out}
