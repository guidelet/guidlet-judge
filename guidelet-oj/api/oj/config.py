"""Cấu hình đọc từ biến môi trường. Khoá API không bao giờ in ra log."""
import os, re
from pathlib import Path

HOME = Path(os.environ.get("OJ_HOME", Path(__file__).resolve().parents[2]))
DATA = Path(os.environ.get("OJ_DATA", HOME / "data")); DATA.mkdir(parents=True, exist_ok=True)
DB_URL = os.environ.get("OJ_DB_URL", f"sqlite:///{DATA / 'oj.sqlite3'}")
STATIC_DIR = Path(os.environ.get("OJ_STATIC", HOME / "web" / "dist"))
TESTGEN_URL = os.environ.get("OJ_TESTGEN_URL", "http://127.0.0.1:8010").rstrip("/")
OLLAMA_URL = os.environ.get("OJ_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.environ.get("OJ_MODEL", "gemma4:31b-cloud")
JUDGE_WORKERS = int(os.environ.get("OJ_JUDGE_WORKERS", "2"))
KEY_SOURCES = [(Path.home() / "guidelet-codegen/.env", "JUDGE_API_KEY"),
               (Path.home() / "guidlet-judge/.env", "KTOXZ_TESTGEN_API_KEY")]


def judge_key() -> str:
    if os.environ.get("OJ_JUDGE_KEY"):
        return os.environ["OJ_JUDGE_KEY"]
    for path, var in KEY_SOURCES:
        try:
            m = re.search(rf"^{var}=(.*)$", path.read_text(), re.M)
        except OSError:
            continue
        if m and m.group(1).strip().strip('"'):
            return m.group(1).strip().strip('"')
    raise RuntimeError("không tìm thấy khoá máy chấm")
