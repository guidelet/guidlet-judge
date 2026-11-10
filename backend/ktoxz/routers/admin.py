"""Thống kê nhanh cho admin (F4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.deps import get_db
from ktoxz.models import Problem, Submission, Testcase, User
from ktoxz.ports import JsonDict
from ktoxz.services.auth_service import require_admin

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/stats")
async def stats(
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    async def count(query: Select[int]) -> int:
        return int((await db.execute(query)).scalar_one())

    users_total = await count(select(func.count()).select_from(User))
    users_active = await count(select(func.count()).select_from(User).where(User.active.is_(True)))
    problems_total = await count(
        select(func.count()).select_from(Problem).where(Problem.deleted_at.is_(None))
    )
    testcases_total = await count(select(func.count()).select_from(Testcase))
    submissions_total = await count(select(func.count()).select_from(Submission))
    queued = await count(
        select(func.count())
        .select_from(Submission)
        .where(Submission.status.in_(("QUEUED", "COMPILING", "RUNNING")))
    )

    verdicts: dict[str, int] = {}
    r = await db.execute(
        select(Submission.verdict, func.count())
        .where(Submission.verdict.is_not(None))
        .group_by(Submission.verdict)
    )
    for verdict, n in r.fetchall():
        verdicts[str(verdict)] = int(n)

    return {
        "users": {"total": users_total, "active": users_active},
        "problems": problems_total,
        "testcases": testcases_total,
        "submissions": {
            "total": submissions_total,
            "inFlight": queued,
            "verdicts": verdicts,
        },
    }
