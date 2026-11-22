"""Judge worker: nhận job từ queue (lease), chấm qua testgen runner.

Chạy độc lập với API:  python -m ktoxz.services.worker
Lease 30s + heartbeat 5s: Docker build/SSH của testgen có thể lâu hơn
lease đầu tiên, nên gia hạn trong lúc chờ.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal

import sqlalchemy as sa
from sqlalchemy.exc import SQLAlchemyError

from ktoxz.adapters.database import Database
from ktoxz.config import get_settings
from ktoxz.container import build_worker_container
from ktoxz.domain.judging import TestSpec, score_submission
from ktoxz.domain.lifecycle import JobLifecycle
from ktoxz.errors import KtoxzError
from ktoxz.logging_setup import get_logger, setup_logging
from ktoxz.models import JudgeJob, Problem, Submission, Testcase, TestResult, new_id, utcnow
from ktoxz.ports import JudgeGateway, JudgeTest

log = get_logger("judge-worker")

LEASE_SECONDS = 30
HEARTBEAT_SECONDS = 5


class SubmissionNotJudgeable(KtoxzError):
    """Submission hoặc bài toán không đủ dữ liệu để chấm."""


class JudgeWorker(JobLifecycle[JudgeJob, str]):
    """Vòng đời một job chấm: claim (lease) → chấm → ghi DONE, hoặc ghi IE/FAILED.

    Args:
        database: Kết nối DB.
        judge: Gateway chấm bài.
        worker_id: Định danh tiến trình giữ lease.
    """

    def __init__(self, database: Database, judge: JudgeGateway, worker_id: str) -> None:
        self._db = database
        self._judge = judge
        self.worker_id = worker_id

    def describe(self, job: JudgeJob) -> str:
        return f"submission={job.submission_id}"

    async def claim(self) -> JudgeJob | None:
        """Nhận nguyên tử một job QUEUED (hoặc job RUNNING đã hết lease)."""
        async with self._db.session_scope() as db:
            result = await db.execute(
                sa.text(
                    """
                    UPDATE judge_jobs SET status = 'RUNNING', attempts = attempts + 1,
                        lease_owner = :worker, lease_until = now() + interval '30 seconds',
                        updated_at = now()
                    WHERE id = (
                        SELECT id FROM judge_jobs
                        WHERE status = 'QUEUED'
                           OR (status = 'RUNNING' AND (lease_until IS NULL OR lease_until < now()))
                        ORDER BY created_at
                        LIMIT 1
                        FOR UPDATE SKIP LOCKED
                    )
                    RETURNING id, submission_id, attempts
                    """
                ),
                {"worker": self.worker_id},
            )
            row = result.first()
            if row is None:
                return None
            return JudgeJob(id=row[0], submission_id=row[1], attempts=row[2])

    async def execute(self, job: JudgeJob) -> str:
        """Chấm submission của job và ghi kết quả trong cùng một giao dịch.

        Returns:
            Verdict tổng (AC, WA, RE, TLE, CE, MLE, OLE).

        Raises:
            SubmissionNotJudgeable: submission không tồn tại hoặc bài chưa có testcase.
            JudgeUnavailable: dịch vụ chấm lỗi hạ tầng hoặc trả dữ liệu sai định dạng.
            JudgeRequestError: yêu cầu chấm không hợp lệ hoặc vượt giới hạn kích thước.
        """
        async with self._db.session_scope() as db:
            r = await db.execute(
                sa.select(Submission, Problem)
                .join(Problem, Problem.id == Submission.problem_id)
                .where(Submission.id == job.submission_id)
            )
            row = r.first()
            if row is None:
                raise SubmissionNotJudgeable(f"Submission {job.submission_id} không tồn tại")
            submission, problem = row
            tc = await db.execute(
                sa.select(Testcase).where(Testcase.problem_id == problem.id).order_by(Testcase.ordinal)
            )
            tests = list(tc.scalars().all())
            if not tests:
                raise SubmissionNotJudgeable("Bài toán chưa có testcase")

            submission.status = "COMPILING"
            submission.started_at = utcnow()
            submission.completed_at = None
            submission.compile_output = None
            submission.verdict = None
            submission.score = 0
            submission.max_score = sum(t.points for t in tests)
            await db.execute(sa.delete(TestResult).where(TestResult.submission_id == submission.id))
            await db.flush()

            heartbeat = asyncio.create_task(self._heartbeat(job.id))
            try:
                payload = await self._judge.evaluate(
                    language=submission.language,
                    source=submission.source,
                    time_limit_ms=problem.time_limit_ms,
                    memory_limit_mb=problem.memory_limit_mb,
                    checker_type=problem.checker_type,
                    tests=[JudgeTest(t.id, t.input_text, t.expected_output) for t in tests],
                )
                outcome = score_submission([TestSpec(t.id, t.ordinal, t.points) for t in tests], payload)
                for scored in outcome.tests:
                    db.add(
                        TestResult(
                            id=new_id("res"),
                            submission_id=submission.id,
                            testcase_id=scored.testcase_id,
                            ordinal=scored.ordinal,
                            verdict=scored.verdict,
                            elapsed_ms=scored.elapsed_ms,
                            stdout_preview=scored.stdout_preview,
                            stderr_preview=scored.stderr_preview,
                            points_awarded=scored.points_awarded,
                        )
                    )
                submission.status = outcome.verdict
                submission.verdict = outcome.verdict
                submission.score = outcome.score
                submission.max_score = outcome.max_score
                submission.compile_output = outcome.compile_output
                submission.completed_at = utcnow()
                await db.execute(
                    sa.text(
                        "UPDATE judge_jobs SET status = 'DONE', lease_owner = NULL, "
                        "lease_until = NULL, updated_at = now() WHERE id = :jid"
                    ),
                    {"jid": job.id},
                )
                return outcome.verdict
            finally:
                heartbeat.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await heartbeat

    async def on_success(self, job: JudgeJob, result: str) -> None:
        log.info("job_done", submission=job.submission_id, verdict=result)

    async def on_failure(self, job: JudgeJob, exc: Exception) -> None:
        async with self._db.session_scope() as db:
            await db.execute(
                sa.text(
                    "UPDATE submissions SET status = 'IE', verdict = 'IE', completed_at = now() WHERE id = :sid"
                ),
                {"sid": job.submission_id},
            )
            await db.execute(
                sa.text(
                    "UPDATE judge_jobs SET status = 'FAILED', last_error = :err, "
                    "lease_owner = NULL, lease_until = NULL, updated_at = now() "
                    "WHERE id = :jid"
                ),
                {"err": str(exc)[:2048], "jid": job.id},
            )

    async def _heartbeat(self, job_id: str) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                async with self._db.session_scope() as db:
                    await db.execute(
                        sa.text(
                            "UPDATE judge_jobs SET lease_until = now() + interval '30 seconds', "
                            "updated_at = now() WHERE id = :jid AND lease_owner = :worker "
                            "AND status = 'RUNNING'"
                        ),
                        {"jid": job_id, "worker": self.worker_id},
                    )
            except SQLAlchemyError as e:
                # mất một nhịp gia hạn chưa làm hỏng job; nhịp sau thử lại
                log.warning("heartbeat_failed", job=job_id, error=str(e)[:200])


async def main() -> None:
    setup_logging()
    settings = get_settings()
    worker_id = os.environ.get("KTOXZ_JUDGE_WORKER_ID", f"worker-{os.getpid()}")
    container = build_worker_container(settings)
    worker = JudgeWorker(container.database, container.judge, worker_id)
    stop = asyncio.Event()

    def _stop(*_: object) -> None:
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError):
            loop.add_signal_handler(sig, _stop)

    log.info(
        "judge_worker_started",
        worker=worker_id,
        testgen=settings.testgen_api_url,
        poll_ms=settings.judge_poll_ms,
    )
    try:
        while not stop.is_set():
            worked = await worker.run_once()
            if not worked:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), timeout=settings.judge_poll_ms / 1000.0)
    finally:
        await container.aclose()
        log.info("judge_worker_stopped", worker=worker_id)


if __name__ == "__main__":
    asyncio.run(main())
