"""F6 — assistant: threads, run pipeline, SSE, cancel, tool scoping (harness giả)."""

from __future__ import annotations

import asyncio

import pytest

from ktoxz.services.agent_tools import RunScope
from tests.conftest import csrf_headers


class FakeHarness:
    """Thay HarnessService: yield tokens + 1 tool call, không đụng Ollama."""

    def __init__(self):
        self.cancelled: list[str] = []
        self.stream_calls = 0

    async def cancel(self, thread_id):
        self.cancelled.append(thread_id)

    async def stream(self, *, scope, system_prompt, history, user_envelope, recursion_limit=None):
        self.stream_calls += 1
        from ktoxz.ports import AgentEvent as HarnessEvent

        yield HarnessEvent("token", {"text": "Kết quả "})
        yield HarnessEvent("tool_started", {"tool_call_id": "c1", "name": "list_problems", "args": "{}"})
        yield HarnessEvent(
            "tool_finished",
            {"tool_call_id": "c1", "name": "list_problems", "result": "- id=prb_x | Tổng hai số"},
        )
        yield HarnessEvent("token", {"text": "có 1 bài: Tổng hai số."})
        yield HarnessEvent("usage", {"input_tokens": 10, "output_tokens": 5})
        yield HarnessEvent("done", {})


@pytest.fixture
def fake_harness(monkeypatch, app):
    fake = FakeHarness()
    fake.executor = app.state.container.executor
    monkeypatch.setattr(fake.executor, "agent", fake)
    return fake


async def _new_thread(client) -> str:
    response = await client.post("/api/v1/assistant/threads", json={}, headers=csrf_headers(client))
    assert response.status_code == 201, response.text
    return response.json()["thread"]["id"]


async def _send(client, thread_id: str, content: str):
    response = await client.post(
        f"/api/v1/assistant/threads/{thread_id}/messages",
        json={"content": content},
        headers=csrf_headers(client),
    )
    assert response.status_code == 202, response.text
    return response.json()


async def _wait_run_done(client, run_id: str, timeout=10.0):
    async def fetch():
        return (await client.get(f"/api/v1/assistant/runs/{run_id}")).json()["run"]["status"]

    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        status = await fetch()
        if status in ("completed", "failed", "cancelled"):
            return status
        await asyncio.sleep(0.1)
    return await fetch()


async def test_thread_crud_and_ownership(admin_client, user_client):
    thread_id = await _new_thread(admin_client)
    # user thường không thấy thread của admin
    response = await user_client.get(f"/api/v1/assistant/threads/{thread_id}")
    assert response.status_code == 404
    mine = (await user_client.get("/api/v1/assistant/threads")).json()["threads"]
    assert all(t["id"] != thread_id for t in mine)
    response = await admin_client.delete(
        f"/api/v1/assistant/threads/{thread_id}", headers=csrf_headers(admin_client)
    )
    assert response.status_code == 200


async def test_message_run_completes_with_events(admin_client, fake_harness):
    thread_id = await _new_thread(admin_client)
    body = await _send(admin_client, thread_id, "Có bài nào không?")
    run_id = body["run"]["id"]

    status = await _wait_run_done(admin_client, run_id)
    assert status == "completed"
    assert fake_harness.stream_calls == 1

    detail = (await admin_client.get(f"/api/v1/assistant/runs/{run_id}")).json()
    assert detail["assistantMessage"]["content"] == "Kết quả có 1 bài: Tổng hai số."
    assert detail["run"]["usage"]["output_tokens"] == 5
    assert detail["toolActivity"][0]["name"] == "list_problems"
    assert detail["toolActivity"][0]["status"] == "finished"

    # thread hết run active
    thread = (await admin_client.get(f"/api/v1/assistant/threads/{thread_id}")).json()
    assert thread["thread"]["activeRunId"] is None
    assert len(thread["messages"]) == 2

    # lượt thứ hai bị từ chối khi đang chạy? — đã xong nên cho phép
    body = await _send(admin_client, thread_id, "Thêm chi tiết")
    assert body["run"]["status"] in ("queued", "running")


async def test_sse_stream_and_resume(admin_client, fake_harness):
    thread_id = await _new_thread(admin_client)
    body = await _send(admin_client, thread_id, "Liệt kê bài")
    run_id = body["run"]["id"]
    await _wait_run_done(admin_client, run_id)

    response = await admin_client.get(f"/api/v1/assistant/runs/{run_id}/events")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    raw = response.text
    types = []
    for line in raw.splitlines():
        if line.startswith("event: "):
            types.append(line[7:])
    assert "run_started" in types
    assert "token_delta" in types
    assert "tool_started" in types and "tool_finished" in types
    assert "run_completed" in types

    # resume từ giữa: chỉ nhận sự kiện sau seq 2
    response = await admin_client.get(f"/api/v1/assistant/runs/{run_id}/events?after=2")
    resumed_types = [line[7:] for line in response.text.splitlines() if line.startswith("event: ")]
    assert "run_started" not in resumed_types
    assert "run_completed" in resumed_types


async def test_cancel_run(admin_client, fake_harness, monkeypatch):
    class SlowHarness(FakeHarness):
        def __init__(self):
            super().__init__()
            self.stop = asyncio.Event()

        async def cancel(self, thread_id):
            await super().cancel(thread_id)
            self.stop.set()

        async def stream(self, **kwargs):
            from ktoxz.ports import AgentEvent as HarnessEvent

            yield HarnessEvent("token", {"text": "đang"})
            await self.stop.wait()
            yield HarnessEvent("done", {})

    slow = SlowHarness()
    monkeypatch.setattr(fake_harness.executor, "agent", slow)

    thread_id = await _new_thread(admin_client)
    body = await _send(admin_client, thread_id, "Câu hỏi chậm")
    run_id = body["run"]["id"]
    await asyncio.sleep(0.3)
    response = await admin_client.post(
        f"/api/v1/assistant/runs/{run_id}/cancel", headers=csrf_headers(admin_client)
    )
    assert response.status_code == 200
    status = await _wait_run_done(admin_client, run_id)
    assert status == "cancelled"
    assert slow.cancelled  # đã gọi cancel harness thật


async def test_active_run_blocks_new_message(admin_client, fake_harness, monkeypatch):
    class SlowHarness(FakeHarness):
        def __init__(self):
            super().__init__()
            self.stop = asyncio.Event()

        async def cancel(self, thread_id):
            await super().cancel(thread_id)
            self.stop.set()

        async def stream(self, **kwargs):
            from ktoxz.ports import AgentEvent as HarnessEvent

            yield HarnessEvent("token", {"text": "…"})
            await self.stop.wait()
            yield HarnessEvent("done", {})

    slow = SlowHarness()
    monkeypatch.setattr(fake_harness.executor, "agent", slow)
    thread_id = await _new_thread(admin_client)
    await _send(admin_client, thread_id, "lượt 1")
    await asyncio.sleep(0.3)
    response = await admin_client.post(
        f"/api/v1/assistant/threads/{thread_id}/messages",
        json={"content": "lượt 2"},
        headers=csrf_headers(admin_client),
    )
    assert response.status_code == 409
    # dọn dẹp run đang treo cho test kế tiếp
    detail = (await admin_client.get(f"/api/v1/assistant/threads/{thread_id}")).json()
    if detail["thread"]["activeRunId"]:
        await admin_client.post(
            f"/api/v1/assistant/runs/{detail['thread']['activeRunId']}/cancel",
            headers=csrf_headers(admin_client),
        )


async def test_tool_scoping_by_role(user_client, admin_client, client, app):
    """list_submissions của user thường không thấy submission của người khác."""
    # sv001 nộp 1 bài
    problems = (await client.get("/api/v1/problems")).json()["problems"]
    pid = next(p["id"] for p in problems if p["slug"] == "tong-hai-so")
    response = await user_client.post(
        "/api/v1/submissions",
        json={"problemId": pid, "source": "print(3)", "language": "python"},
        headers=csrf_headers(user_client),
    )
    assert response.status_code == 202

    tools = {t.name: t for t in app.state.container.agent_tools}
    assert set(tools) == {
        "list_problems",
        "get_problem",
        "search_statements",
        "list_submissions",
        "get_submission_result",
        "get_queue_status",
        "list_generation_jobs",
        "get_generation_job",
        "get_certified_suite",
    }

    # user thường: scope của sv001 → thấy đúng submission của mình
    users = (await admin_client.get("/api/v1/users")).json()["users"]
    sv = next(u for u in users if u["username"] == "sv001")
    from ktoxz.services.agent_tools import current_scope

    token = current_scope.set(
        RunScope(run_id="run_test", user_id=sv["id"], thread_id="thd_test", is_admin=False)
    )
    try:
        out = await tools["list_submissions"].coroutine(limit=10)
        assert "sv001" in out
        mine = (await user_client.get("/api/v1/submissions", headers=csrf_headers(user_client))).json()[
            "submissions"
        ]
        sid = mine[0]["id"]
        detail = await tools["get_submission_result"].coroutine(submission_id=sid)
        assert sid in detail
        # submission id không tồn tại → gợi ý thân thiện
        missing = await tools["get_submission_result"].coroutine(submission_id="sub_khongco")
        assert "Không tìm thấy" in missing
    finally:
        current_scope.reset(token)


async def test_get_problem_hides_hidden_tests(client, app):
    from ktoxz.services.agent_tools import current_scope

    tools = {t.name: t for t in app.state.container.agent_tools}
    problems = (await client.get("/api/v1/problems")).json()["problems"]
    pid = next(p["id"] for p in problems if p["slug"] == "tong-hai-so")
    token = current_scope.set(RunScope(run_id="run_t", user_id="usr_t", thread_id="thd_t", is_admin=False))
    try:
        out = await tools["get_problem"].coroutine(problem_id=pid)
    finally:
        current_scope.reset(token)
    assert "1 2" not in out  # input ẩn không bao giờ xuất hiện
    assert "Tổng hai số" in out
    assert "input ẩn không hiển thị" in out


async def test_get_problem_includes_statement(client, app):
    """Tái hiện lỗi: thiếu tiền tố f nên đề bài hiện thành chữ '{row[2]}'."""
    from ktoxz.services.agent_tools import current_scope

    tools = {t.name: t for t in app.state.container.agent_tools}
    problems = (await client.get("/api/v1/problems")).json()["problems"]
    pid = next(p["id"] for p in problems if p["slug"] == "tong-hai-so")
    token = current_scope.set(RunScope(run_id="run_t", user_id="usr_t", thread_id="thd_t", is_admin=False))
    try:
        out = await tools["get_problem"].coroutine(problem_id=pid)
    finally:
        current_scope.reset(token)
    assert "{row[2]}" not in out
    assert "Hãy in ra tổng a + b" in out
