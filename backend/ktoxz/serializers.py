"""DTO camelCase — giữ nguyên hợp đồng JSON của bản platform cũ."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ktoxz.models import (
    AssistantMessage,
    AssistantThread,
    Problem,
    Run,
    Submission,
    Testcase,
    TestResult,
    ToolRun,
    User,
)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def user_dto(user: User, *, submission_count: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "active": user.active,
        "mustChangePassword": user.must_change_password,
        "createdAt": _iso(user.created_at),
        "updatedAt": _iso(user.updated_at),
    }
    if submission_count is not None:
        out["submissionCount"] = submission_count
    return out


def problem_dto(
    problem: Problem,
    *,
    test_count: int | None = None,
    total_points: int | None = None,
    samples: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": problem.id,
        "slug": problem.slug,
        "title": problem.title,
        "statement": problem.statement,
        "timeLimitMs": problem.time_limit_ms,
        "memoryLimitMb": problem.memory_limit_mb,
        "checkerType": problem.checker_type,
        "allowedLanguages": problem.allowed_languages or [],
        "status": problem.status,
        "createdAt": _iso(problem.created_at),
        "updatedAt": _iso(problem.updated_at),
    }
    if test_count is not None:
        out["testCount"] = test_count
    if total_points is not None:
        out["totalPoints"] = total_points
    if samples is not None:
        out["samples"] = samples
    return out


def testcase_dto(testcase: Testcase) -> dict[str, Any]:
    return {
        "id": testcase.id,
        "ordinal": testcase.ordinal,
        "input": testcase.input_text,
        "expectedOutput": testcase.expected_output,
        "visibility": "hidden" if testcase.hidden else "sample",
        "points": testcase.points,
    }


def submission_dto(
    submission: Submission,
    tests: list[TestResult],
    *,
    problem_title: str | None = None,
    username: str | None = None,
    include_source: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": submission.id,
        "problemId": submission.problem_id,
        "problemTitle": problem_title or None,
        "userId": submission.user_id,
        "username": username or None,
        "language": submission.language,
        "status": submission.status,
        "verdict": submission.verdict,
        "compileOutput": submission.compile_output,
        "score": submission.score,
        "maxScore": submission.max_score,
        "createdAt": _iso(submission.created_at),
        "startedAt": _iso(submission.started_at),
        "completedAt": _iso(submission.completed_at),
        "tests": [
            {
                "ordinal": t.ordinal,
                "verdict": t.verdict,
                "elapsedMs": t.elapsed_ms,
                "memoryKb": t.memory_kb,
                "pointsAwarded": t.points_awarded,
            }
            for t in tests
        ],
    }
    if include_source:
        out["source"] = submission.source
    return out


def thread_dto(thread: AssistantThread) -> dict[str, Any]:
    return {
        "id": thread.id,
        "title": thread.title,
        "activeRunId": thread.active_run_id,
        "createdAt": _iso(thread.created_at),
        "updatedAt": _iso(thread.updated_at),
    }


def message_dto(message: AssistantMessage) -> dict[str, Any]:
    return {
        "id": message.id,
        "threadId": message.thread_id,
        "sequence": message.sequence,
        "role": message.role,
        "content": message.content,
        "status": message.status,
        "runId": message.run_id,
        "createdAt": _iso(message.created_at),
    }


def run_dto(run: Run) -> dict[str, Any]:
    return {
        "id": run.id,
        "threadId": run.thread_id,
        "status": run.status,
        "error": run.error,
        "usage": run.usage or {},
        "startedAt": _iso(run.started_at),
        "finishedAt": _iso(run.finished_at),
        "createdAt": _iso(run.created_at),
    }


def tool_run_dto(tool_run: ToolRun) -> dict[str, Any]:
    return {
        "id": tool_run.id,
        "runId": tool_run.run_id,
        "toolCallId": tool_run.tool_call_id,
        "name": tool_run.tool_name,
        "args": tool_run.args or {},
        "status": tool_run.status,
        "resultSummary": tool_run.result_summary,
        "startedAt": _iso(tool_run.started_at),
        "finishedAt": _iso(tool_run.finished_at),
    }
