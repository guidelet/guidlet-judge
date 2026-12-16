"""Cấu hình đọc từ biến môi trường. Khoá API không bao giờ in ra log."""

import os
from pathlib import Path

HOME = Path(os.environ.get("OJ_HOME", Path(__file__).resolve().parents[2]))
DATA = Path(os.environ.get("OJ_DATA", HOME / "data"))
DATA.mkdir(parents=True, exist_ok=True)
DB_URL = os.environ.get("OJ_DB_URL", f"sqlite:///{DATA / 'oj.sqlite3'}")
STATIC_DIR = Path(os.environ.get("OJ_STATIC", HOME / "web" / "dist"))
TESTGEN_URL = os.environ.get("OJ_TESTGEN_URL", "http://127.0.0.1:8010").rstrip("/")
OLLAMA_URL = os.environ.get("OJ_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.environ.get("OJ_MODEL", "gemma4:31b-cloud")
JUDGE_WORKERS = int(os.environ.get("OJ_JUDGE_WORKERS", "2"))
RAG_URL = os.environ.get("OJ_RAG_URL", "http://127.0.0.1:8120")
RAG_SOURCE = (
    Path(os.environ.get("OJ_HOME", Path.home() / "guidelet-oj")) / "data/rag/source/cpalgo_chunks.jsonl"
)


def env_flag(name: str, default: str = "1") -> bool:
    return os.environ.get(name, default) == "1"


def trust_cf_header() -> bool:
    return env_flag("OJ_TRUST_CF_HEADER", "0")


def judge_key() -> str:
    key = os.environ.get("OJ_JUDGE_KEY")
    if not key:
        raise RuntimeError("Cần cấu hình OJ_JUDGE_KEY trước khi khởi động Guidelet OJ")
    return key
