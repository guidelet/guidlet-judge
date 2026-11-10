"""Thứ tự bước của JobLifecycle."""

from __future__ import annotations

from ktoxz.domain.lifecycle import JobLifecycle


class Recorder(JobLifecycle[str, int]):
    def __init__(self, jobs: list[str], fail: bool = False) -> None:
        self.jobs = jobs
        self.fail = fail
        self.calls: list[str] = []

    async def claim(self) -> str | None:
        self.calls.append("claim")
        return self.jobs.pop(0) if self.jobs else None

    async def execute(self, job: str) -> int:
        self.calls.append(f"execute:{job}")
        if self.fail:
            raise RuntimeError("boom")
        return len(job)

    async def on_success(self, job: str, result: int) -> None:
        self.calls.append(f"success:{result}")

    async def on_failure(self, job: str, exc: Exception) -> None:
        self.calls.append(f"failure:{exc}")


async def test_success_path() -> None:
    lc = Recorder(["abc"])
    assert await lc.run_once() is True
    assert lc.calls == ["claim", "execute:abc", "success:3"]


async def test_failure_path_records_and_continues() -> None:
    lc = Recorder(["abc"], fail=True)
    assert await lc.run_once() is True
    assert lc.calls == ["claim", "execute:abc", "failure:boom"]


async def test_empty_queue() -> None:
    lc = Recorder([])
    assert await lc.run_once() is False
    assert lc.calls == ["claim"]
