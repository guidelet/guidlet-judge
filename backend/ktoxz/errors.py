"""Cây exception của KtoxzJudge (E2).

Mọi lỗi nghiệp vụ và lỗi hạ tầng đã được adapter chuyển đổi đều kế thừa
`KtoxzError`, để tầng gọi bắt đúng loại thay vì `Exception`.
"""

from __future__ import annotations

from fastapi import HTTPException


class KtoxzError(Exception):
    """Gốc của mọi lỗi do KtoxzJudge ném ra."""


class ApiError(HTTPException, KtoxzError):
    """Lỗi trả về client với mã và thông báo rõ ràng (V4).

    Args:
        code: Mã lỗi ổn định mà web đang dựa vào.
        message: Thông báo cho người dùng.
        status_code: Mã HTTP.
    """

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(status_code=status_code, detail=message)
        self.error_code = code
        self.error_message = message


class JudgeUnavailable(KtoxzError):
    """Dịch vụ chấm (TestcaseGenerator) không kết nối được hoặc trả kết quả sai định dạng."""


class TestgenUnavailable(KtoxzError):
    """API đọc dữ liệu của TestcaseGenerator lỗi hoặc không kết nối được."""

    __test__ = False  # tên bắt đầu bằng "Test": không để pytest thu thập


class ModelProviderError(KtoxzError):
    """Model chat (Ollama) không sẵn sàng hoặc trả phản hồi hỏng.

    Args:
        message: Mô tả lỗi.
        transient: True nếu có thể thử lại.
    """

    def __init__(self, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.transient = transient


class AgentRuntimeError(KtoxzError):
    """Harness agent không dựng được hoặc lỗi khi chạy."""
