"""F3 — submissions + judge worker (judge giả, không cần testgen chạy)."""

from __future__ import annotations

import sqlalchemy as sa

from ktoxz.db import session_scope
from ktoxz.models import JudgeJob, Problem, Submission, Testcase, new_id
from ktoxz.services import worker as judge_worker
from tests.conftest import csrf_headers


class FakeJudge:
    def __init__(self, compile_error=None, verdicts=None):
        self.compile_error = compile_error
        self.verdicts = verdicts or ["AC", "AC", "AC"]
        self.calls: list[dict] = []

    async def evaluate(self, *, language, source, time_limit_ms, memory_limit_mb,
                       checker_type, tests):
        self.calls.append({"language": language, "source": source, "tests": list(tests)})
        if self.compile_error is not None:
            return {"mode": "ONLINE_JUDGE", "compileError": self.compile_error,
                    "results": []}
        return {
            "mode": "ONLINE_JUDGE",
            "results": [
                {"id": t["id"], "verdict": v, "stdout": "", "stderr": "",
                 "elapsedMs": 12}
                for t, v in zip(tests, self.verdicts)
            ],
        }


async def _submit(user_client, problem_id: str, source="print(3)") -> str:
    response = await user_client.post(
        "/api/v1/submissions",
        json={"problemId": problem_id, "source": source, "language": "python"},
        headers=csrf_headers(user_client),
    )
    assert response.status_code == 202, response.text
    return response.json()["submission"]["id"]


async def _sample_problem_id(client) -> str:
    problems = (await client.get("/api/v1/problems")).json()["problems"]
    return next(p["id"] for p in problems if p["slug"] == "tong-hai-so")


async def test_submit_creates_queued_job(user_client, client):
    pid = await _sample_problem_id(client)
    sid = await _submit(user_client, pid)
    detail = (
        await user_client.get(f"/api/v1/submissions/{sid}",
                              headers=csrf_headers(user_client))
    ).json()["submission"]
    assert detail["status"] == "QUEUED"
    # maxScore chỉ có sau khi worker chấm (giống hợp đồng bản cũ)
    assert detail["maxScore"] == 0
    async with session_scope() as db:
        jobs = (
            await db.execute(sa.select(JudgeJob).where(JudgeJob.submission_id == sid))
        ).scalars().all()
        assert len(jobs) == 1 and jobs[0].status == "QUEUED"


async def test_submit_validations(user_client, admin_client, client):
    response = await user_client.post(
        "/api/v1/submissions",
        json={"problemId": "prb_khongtontai", "source": "x", "language": "python"},
        headers=csrf_headers(user_client),
    )
    assert response.status_code == 404

    # bài chỉ cho python → từ chối cpp
    response = await admin_client.post(
        "/api/v1/problems",
        json={"title": "Chỉ Python", "statement": "Đề", "allowedLanguages": ["python"]},
        headers=csrf_headers(admin_client),
    )
    pid = response.json()["problem"]["id"]
    response = await user_client.post(
        "/api/v1/submissions",
        json={"problemId": pid, "source": "int main(){}", "language": "cpp"},
        headers=csrf_headers(user_client),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "LANGUAGE_NOT_ALLOWED"


async def test_submission_privacy(user_client, admin_client, client):
    from httpx import ASGITransport, AsyncClient

    from ktoxz.main import create_app
    from tests.conftest import create_user, login

    pid = await _sample_problem_id(client)
    sid = await _submit(user_client, pid)
    # user khác (không phải chủ, không phải admin) → 403
    await create_user(admin_client, "sv002", "sinhvien456")
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as other:
        await login(other, "sv002", "sinhvien456")
        response = await other.get(f"/api/v1/submissions/{sid}")
        assert response.status_code == 403
    # anonymous → 401
    anon = AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")
    response = await anon.get(f"/api/v1/submissions/{sid}")
    assert response.status_code == 401
    await anon.aclose()
    # admin xem được kèm source
    response = await admin_client.get(f"/api/v1/submissions/{sid}",
                                      headers=csrf_headers(admin_client))
    assert response.status_code == 200
    assert response.json()["submission"]["source"] == "print(3)"


async def test_worker_all_ac(user_client, client):
    pid = await _sample_problem_id(client)
    sid = await _submit(user_client, pid, source="print(3)")
    job = JudgeJob(id=new_id("job"), submission_id=sid, attempts=0)
    verdict = await judge_worker.process_job(job, "test-worker", FakeJudge())
    assert verdict == "AC"
    detail = (
        await user_client.get(f"/api/v1/submissions/{sid}",
                              headers=csrf_headers(user_client))
    ).json()["submission"]
    assert detail["status"] == "AC"
    assert detail["score"] == 3
    assert detail["maxScore"] == 3
    assert [t["verdict"] for t in detail["tests"]] == ["AC", "AC", "AC"]


async def test_worker_partial_then_compile_error(user_client, client):
    pid = await _sample_problem_id(client)
    sid = await _submit(user_client, pid, source="print(9)")
    job = JudgeJob(id=new_id("job"), submission_id=sid, attempts=0)
    verdict = await judge_worker.process_job(
        job, "test-worker", FakeJudge(verdicts=["AC", "WA", "TLE"])
    )
    assert verdict == "WA"
    detail = (
        await user_client.get(f"/api/v1/submissions/{sid}",
                              headers=csrf_headers(user_client))
    ).json()["submission"]
    assert detail["score"] == 1
    assert [t["verdict"] for t in detail["tests"]] == ["AC", "WA", "TLE"]

    # rejudge: lần này lỗi biên dịch
    sid2 = await _submit(user_client, pid, source="print(")
    job2 = JudgeJob(id=new_id("job"), submission_id=sid2, attempts=0)
    verdict = await judge_worker.process_job(
        job2, "test-worker", FakeJudge(compile_error="SyntaxError: unexpected EOF")
    )
    assert verdict == "CE"
    detail = (
        await user_client.get(f"/api/v1/submissions/{sid2}",
                              headers=csrf_headers(user_client))
    ).json()["submission"]
    assert detail["status"] == "CE"
    assert "SyntaxError" in detail["compileOutput"]


async def test_worker_marks_ie_on_judge_failure(user_client, client):
    class BrokenJudge:
        async def evaluate(self, **kwargs):
            raise RuntimeError("testgen offline")

    pid = await _sample_problem_id(client)
    sid = await _submit(user_client, pid)
    job = JudgeJob(id=new_id("job"), submission_id=sid, attempts=0)
    worked = await judge_worker.process_next("test-worker", BrokenJudge())
    assert worked is True
    async with session_scope() as db:
        submission = (
            await db.execute(sa.select(Submission).where(Submission.id == sid))
        ).scalar_one()
        assert submission.status == "IE"


async def test_rejudge_admin_only(user_client, admin_client, client):
    pid = await _sample_problem_id(client)
    sid = await _submit(user_client, pid)
    response = await user_client.post(
        f"/api/v1/submissions/{sid}/rejudge", headers=csrf_headers(user_client)
    )
    assert response.status_code == 403
    response = await admin_client.post(
        f"/api/v1/submissions/{sid}/rejudge", headers=csrf_headers(admin_client)
    )
    assert response.status_code == 202
    assert response.json()["submission"]["status"] == "QUEUED"


async def test_queue_scoping(user_client, admin_client, client):
    pid = await _sample_problem_id(client)
    sid = await _submit(user_client, pid)
    mine = (await user_client.get("/api/v1/queue",
                                  headers=csrf_headers(user_client))).json()["submissions"]
    assert [s["id"] for s in mine] == [sid]
    everything = (
        await admin_client.get("/api/v1/queue", headers=csrf_headers(admin_client))
    ).json()["submissions"]
    assert any(s["id"] == sid for s in everything)
