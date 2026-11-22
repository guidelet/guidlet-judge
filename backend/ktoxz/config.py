"""Cài đặt ứng dụng KtoxzJudge v2, kiểm tra khi khởi động."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Cấu hình đọc từ biến môi trường `KTOXZ_*` (hoặc `.env`), kiểm khi khởi động (C1).

    Thiếu biến bắt buộc thì `ValidationError` và tiến trình dừng, không chạy với giá trị ngầm.
    """

    model_config = SettingsConfigDict(
        env_prefix="KTOXZ_",
        env_file=(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        # dòng "KEY=" bỏ trống trong .env coi như chưa đặt: biến bắt buộc báo thiếu, biến tùy chọn lấy mặc định
        env_ignore_empty=True,
    )

    # --- Ứng dụng ---
    app_env: str = "development"
    # Chỉ nghe localhost/Tailscale (V5): giá trị bắt buộc khai báo, không ngầm định.
    api_host: str
    api_port: int = 8084
    web_origin: str
    data_dir: str = str(REPO_ROOT / "data")
    admin_username: str = "admin"
    admin_password: str

    # --- Cơ sở dữ liệu (Postgres riêng) ---
    database_url: str

    # --- Dịch vụ ngoài ---
    # Biến cũ giữ tương thích ngược khi `llm_provider=ollama` (không đổi tên biến đang dùng).
    ollama_base_url: str = ""
    chat_model: str = ""
    llm_provider: Literal["ollama", "openai"] = "ollama"
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: SecretStr = Field(default=SecretStr(""))
    llm_context_window: int = Field(default=16384, ge=256)
    llm_max_input_tokens: int = Field(default=12288, ge=1)
    llm_max_output_tokens: int = Field(default=4096, ge=1)
    llm_timeout_seconds: float = Field(default=120.0, gt=0.0, allow_inf_nan=False)
    llm_connect_timeout_seconds: float = Field(default=10.0, gt=0.0, allow_inf_nan=False)
    llm_check_timeout_seconds: float = Field(default=10.0, gt=0.0, allow_inf_nan=False)
    llm_max_attempts: int = Field(default=2, ge=1)
    testgen_api_url: str
    testgen_api_key: str = ""

    # --- Giới hạn chấm bài ---
    max_source_bytes: int = 256 * 1024
    judge_poll_ms: int = 500
    judge_languages_timeout_seconds: float = Field(default=10.0, gt=0.0, allow_inf_nan=False)
    judge_languages_attempts: int = Field(default=3, ge=1)
    judge_connect_timeout_seconds: float = Field(default=10.0, gt=0.0, allow_inf_nan=False)
    judge_evaluate_min_timeout_seconds: float = Field(default=900.0, gt=0.0, allow_inf_nan=False)
    judge_evaluate_base_timeout_seconds: float = Field(default=120.0, ge=0.0, allow_inf_nan=False)
    judge_evaluate_per_test_overhead_seconds: float = Field(default=75.0, ge=0.0, allow_inf_nan=False)
    judge_busy_max_attempts: int = Field(default=30, ge=1)
    judge_busy_max_wait_seconds: float = Field(default=300.0, ge=0.0, allow_inf_nan=False)
    judge_retry_after_default_seconds: float = Field(default=2.0, gt=0.0, allow_inf_nan=False)
    judge_max_test_bytes: int = Field(default=16 * 1024 * 1024, ge=1)
    judge_max_request_bytes: int = Field(default=64 * 1024 * 1024, ge=1)

    # --- Giới hạn harness assistant (F6) ---
    max_tool_steps: int = 100  # recursion_limit
    run_timeout_seconds: int = 600
    max_tool_output_chars: int = 6000
    sse_poll_interval_ms: int = 250
    sse_heartbeat_seconds: int = 15
    session_ttl_hours: int = 24 * 14
    run_lease_seconds: int = 90

    @field_validator("admin_password")
    @classmethod
    def _password_ok(cls, v: str) -> str:
        if cls.model_fields and len(v) < 8:
            raise ValueError("KTOXZ_ADMIN_PASSWORD phải tối thiểu 8 ký tự")
        return v

    @model_validator(mode="after")
    def _validate_llm_settings(self) -> Self:
        if self.llm_max_input_tokens + self.llm_max_output_tokens > self.llm_context_window:
            raise ValueError(
                f"KTOXZ_LLM_MAX_INPUT_TOKENS ({self.llm_max_input_tokens}) + "
                f"KTOXZ_LLM_MAX_OUTPUT_TOKENS ({self.llm_max_output_tokens}) "
                f"phải <= KTOXZ_LLM_CONTEXT_WINDOW ({self.llm_context_window})"
            )
        if self.llm_provider == "ollama":
            resolved_url = self.llm_base_url.strip() or self.ollama_base_url.strip()
            resolved_model = self.llm_model.strip() or self.chat_model.strip()
            if not resolved_url:
                raise ValueError("Thiếu KTOXZ_LLM_BASE_URL (hoặc KTOXZ_OLLAMA_BASE_URL khi dùng ollama)")
            if not resolved_model:
                raise ValueError("Thiếu KTOXZ_LLM_MODEL (hoặc KTOXZ_CHAT_MODEL khi dùng ollama)")
            self.llm_base_url = resolved_url
            self.llm_model = resolved_model
            self.ollama_base_url = resolved_url
            self.chat_model = resolved_model
        else:
            resolved_url = self.llm_base_url.strip()
            resolved_model = self.llm_model.strip()
            if not resolved_url:
                raise ValueError(f"Thiếu KTOXZ_LLM_BASE_URL khi dùng llm_provider={self.llm_provider}")
            if not resolved_model:
                raise ValueError(f"Thiếu KTOXZ_LLM_MODEL khi dùng llm_provider={self.llm_provider}")
            self.llm_base_url = resolved_url
            self.llm_model = resolved_model
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        return p if p.is_absolute() else REPO_ROOT / p

    @property
    def harness_workspace(self) -> Path:
        return self.data_path / "harness"

    @property
    def web_origin_list(self) -> list[str]:
        return [o.strip() for o in self.web_origin.split(",") if o.strip()]

    def ensure_dirs(self) -> None:
        self.data_path.mkdir(parents=True, exist_ok=True)
        self.harness_workspace.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.ensure_dirs()
    return s
