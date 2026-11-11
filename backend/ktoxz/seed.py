"""Seed: tài khoản admin + bài mẫu khi DB trống."""

from __future__ import annotations

from sqlalchemy import select

from ktoxz.adapters.database import Database
from ktoxz.config import Settings
from ktoxz.logging_setup import get_logger
from ktoxz.models import Problem, Testcase, User, new_id
from ktoxz.security import hash_password

log = get_logger(__name__)

SAMPLE_STATEMENT = (
    "Cho hai số nguyên a và b. Hãy in ra tổng a + b.\n\n"
    "## Input\n\nMột dòng gồm hai số nguyên.\n\n"
    "## Output\n\nTổng của hai số."
)


async def run_seed(database: Database, settings: Settings) -> None:
    """Tạo admin và bài mẫu "tong-hai-so" nếu chưa có (chạy lại an toàn)."""
    s = settings
    async with database.session_scope() as db:
        r = await db.execute(select(User).where(User.username == s.admin_username))
        if r.scalar_one_or_none() is None:
            admin = User(
                id=new_id("usr"),
                username=s.admin_username,
                password_hash=hash_password(s.admin_password),
                role="ADMIN",
                must_change_password=True,
            )
            db.add(admin)
            log.info("seeded_admin", username=s.admin_username)

        r = await db.execute(select(Problem).where(Problem.slug == "tong-hai-so"))
        if r.scalar_one_or_none() is None:
            problem = Problem(
                id=new_id("prb"),
                slug="tong-hai-so",
                title="Tổng hai số",
                statement=SAMPLE_STATEMENT,
                time_limit_ms=1000,
                memory_limit_mb=256,
                checker_type="token",
                allowed_languages=[],
            )
            db.add(problem)
            await db.flush()
            for ordinal, inp, out in (
                (1, "1 2\n", "3\n"),
                (2, "-5 8\n", "3\n"),
                (3, "1000000000 1000000000\n", "2000000000\n"),
            ):
                db.add(
                    Testcase(
                        id=new_id("tst"),
                        problem_id=problem.id,
                        ordinal=ordinal,
                        input_text=inp,
                        expected_output=out,
                        hidden=True,
                        points=1,
                    )
                )
            log.info("seeded_sample_problem", slug="tong-hai-so")
