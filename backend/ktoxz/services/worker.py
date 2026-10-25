"""Judge worker: nhận job từ queue (lease), chấm qua testgen runner.

Chạy độc lập với API:  python -m ktoxz.services.worker
Lease 30s + heartbeat 5s — Docker build/SSH của testgen có thể lâu hơn
lease đầu tiên, nên gia hạn trong lúc chờ.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
from datetime import timedelta

import sqlalchemy as sa

from ktoxz.config import get_settings
from ktoxz.db import dispose_engine, session_scope
from ktoxz.logging_setup import get_logger, setup_logging
from ktoxz.models import JudgeJob, Problem, Submission, TestResult, Testcase, new_id, utcnow
from ktoxz.services.judge_client import TestgenJudgeClient, get_judge_client

log = get_logger("judge-worker")

LEASE_SECONDS = 30
HEARTBEAT_SECONDS = 5


async def claim_job(worker_id: str) -> JudgeJob | None:
    """Atomically claim a QUEUED job (or one whose lease expired)."""
    async with session_scope() as db:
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
            {"worker": worker_id},
        )
        row = result.first()
        if row is None:
            return None
        return JudgeJob(id=row[0], submission_id=row[1], attempts=row[2])


async def process_job(job: JudgeJob, worker_id: str, judge: TestgenJudgeClient) -> str:
    settings = get_settings()
    async with session_scope() as db:
        r = await db.execute(
            sa.select(Submission, Problem)
            .join(Problem, Problem.id == Submission.problem_id)
            .where(Submission.id == job.submission_id)
        )
        row = r.first()
        if row is None:
            raise RuntimeError(f"Submission {job.submission_id} không tồn tại")
        submission, problem = row
        r = await db.execute(
            sa.select(Testcase)
            .where(Testcase.problem_id == problem.id)
            .order_by(Testcase.ordinal)
        )
        tests = list(r.scalars().all())
        if not tests:
            raise RuntimeError("Bài toán chưa có testcase")

        max_score = sum(t.points for t in tests)
        submission.status = "COMPILING"
        submission.started_at = utcnow()
        submission.completed_at = None
        submission.compile_output = None
        submission.verdict = None
        submission.score = 0
        submission.max_score = max_score
        await db.execute(
            sa.delete(TestResult).where(TestResult.submission_id == submission.id)
        )
        await db.flush()

        heartbeat = asyncio.create_task(_heartbeat(job.id, worker_id))
        try:
            payload = await judge.evaluate(
                language=submission.language,
                source=submission.source,
                time_limit_ms=problem.time_limit_ms,
                memory_limit_mb=problem.memory_limit_mb,
                checker_type=problem.checker_type,
                tests=[
                    {
                        "id": t.id,
                        "input_text": t.input_text,
                        "expected_output": t.expected_output,
                    }
                    for t in tests
                ],
            )

            overall = "AC"
            score = 0
            if isinstance(payload.get("compileError"), str):
                overall = "CE"
            else:
                submission.status = "RUNNING"
                await db.flush()
                for test, result in zip(tests, payload["results"]):
                    if overall == "AC" and result["verdict"] != "AC":
                        overall = result["verdict"]
                    awarded = test.points if result["verdict"] == "AC" else 0
                    score += awarded
                    db.add(
                        TestResult(
                            id=new_id("res"),
                            submission_id=submission.id,
                            testcase_id=test.id,
                            ordinal=test.ordinal,
                            verdict=result["verdict"],
                            elapsed_ms=int(result["elapsedMs"]),
                            stdout_preview=(result.get("stdout") or "")[:2048],
                            stderr_preview=(result.get("stderr") or "")[:2048],
                            points_awarded=awarded,
                        )
                    )

            submission.status = overall
            submission.verdict = overall
            submission.score = score
            submission.max_score = max_score
            submission.compile_output = (
                payload.get("compileError", "")[:8192] or None
                if isinstance(payload.get("compileError"), str)
                else None
            )
            submission.completed_at = utcnow()
            await db.execute(
                sa.text(
                    "UPDATE judge_jobs SET status = 'DONE', lease_owner = NULL, "
                    "lease_until = NULL, updated_at = now() WHERE id = :jid"
                ),
                {"jid": job.id},
            )
            return overall
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat


async def _heartbeat(job_id: str, worker_id: str) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        with contextlib.suppress(Exception):
            async with session_scope() as db:
                await db.execute(
                    sa.text(
                        "UPDATE judge_jobs SET lease_until = now() + interval '30 seconds', "
                        "updated_at = now() WHERE id = :jid AND lease_owner = :worker "
                        "AND status = 'RUNNING'"
                    ),
                    {"jid": job_id, "worker": worker_id},
                )


async def process_next(worker_id: str, judge: TestgenJudgeClient) -> bool:
    job = await claim_job(worker_id)
    if job is None:
        return False
    try:
        verdict = await process_job(job, worker_id, judge)
        log.info("job_done", submission=job.submission_id, verdict=verdict)
    except Exception as e:  # noqa: BLE001
        log.error("job_failed", submission=job.submission_id, error=str(e)[:400])
        async with session_scope() as db:
            await db.execute(
                sa.text(
                    "UPDATE submissions SET status = 'IE', verdict = 'IE', "
                    "completed_at = now() WHERE id = :sid"
                ),
                {"sid": job.submission_id},
            )
            await db.execute(
                sa.text(
                    "UPDATE judge_jobs SET status = 'FAILED', last_error = :err, "
                    "lease_owner = NULL, lease_until = NULL, updated_at = now() "
                    "WHERE id = :jid"
                ),
                {"err": str(e)[:2048], "jid": job.id},
            )
    return True


async def main() -> None:
    setup_logging()
    settings = get_settings()
    worker_id = os.environ.get("KTOXZ_JUDGE_WORKER_ID", f"worker-{os.getpid()}")
    judge = get_judge_client()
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
        testgen=judge.base_url,
        poll_ms=settings.judge_poll_ms,
    )
    try:
        while not stop.is_set():
            worked = await process_next(worker_id, judge)
            if not worked:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        stop.wait(), timeout=settings.judge_poll_ms / 1000.0
                    )
    finally:
        await judge.aclose()
        await dispose_engine()
        log.info("judge_worker_stopped", worker=worker_id)


if __name__ == "__main__":
    asyncio.run(main())
