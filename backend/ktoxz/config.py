"""Cài đặt ứng dụng KtoxzJudge v2, kiểm tra khi khởi động."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="KTOXZ_",
        env_file=(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Ứng dụng ---
    app_env: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8084
    web_origin: str = "http://localhost:3001,http://127.0.0.1:3001"
    data_dir: str = str(REPO_ROOT / "data")
    admin_username: str = "admin"
    admin_password: str = "admin123!"

    # --- Cơ sở dữ liệu (Postgres riêng, cổng 5433 — không đụng KAgent) ---
    database_url: str = "postgresql+asyncpg://ktoxzjudge:ktoxzjudge@localhost:5433/ktoxzjudge"

    # --- Dịch vụ ngoài ---
    ollama_base_url: str = "http://localhost:11434"
    chat_model: str = "gemma4:31b-cloud"
    testgen_api_url: str = "http://127.0.0.1:8000"
    testgen_api_key: str = ""

    # --- Giới hạn chấm bài ---
    max_source_bytes: int = 256 * 1024
    judge_poll_ms: int = 500

    # --- Giới hạn harness assistant (F6) ---
    max_tool_steps: int = 100          # recursion_limit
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
