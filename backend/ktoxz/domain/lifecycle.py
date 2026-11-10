"""Khung vòng đời job nền (Template Method, A5).

Lớp cha giữ thứ tự bước: nhận job → thực thi → ghi thành công hoặc ghi thất bại.
Lớp con (chấm bài, lượt chạy assistant) cài từng bước.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ktoxz.logging_setup import get_logger

log = get_logger(__name__)


class JobLifecycle[JobT, ResultT](ABC):
    """Thứ tự bước cố định cho một job nền."""

    async def run_once(self) -> bool:
        """Chạy một job nếu có.

        Returns:
            True nếu đã nhận và xử lý một job (thành công hay thất bại), False nếu không có job.
        """
        job = await self.claim()
        if job is None:
            return False
        try:
            result = await self.execute(job)
        except Exception as exc:  # noqa: BLE001 - ranh giới job: lỗi bất kỳ được log và ghi vào job (on_failure), tiến trình chạy tiếp job sau
            log.error("job_failed", job=self.describe(job), error=str(exc)[:400])
            await self.on_failure(job, exc)
            return True
        await self.on_success(job, result)
        return True

    @abstractmethod
    async def claim(self) -> JobT | None:
        """Nhận job tiếp theo (có lease); None nếu hàng đợi trống."""

    @abstractmethod
    async def execute(self, job: JobT) -> ResultT:
        """Thực thi job; ném lỗi để chuyển sang `on_failure`."""

    @abstractmethod
    async def on_success(self, job: JobT, result: ResultT) -> None:
        """Ghi nhận kết quả thành công."""

    @abstractmethod
    async def on_failure(self, job: JobT, exc: Exception) -> None:
        """Ghi nhận thất bại vào nơi lưu trạng thái job."""

    def describe(self, job: JobT) -> str:
        """Mô tả job cho log."""
        return repr(job)
