"""Lập lại toàn bộ chỉ mục RAG từ CSDL guidelet-oj. Chạy: bin/guidelet-oj rag-sync (hoặc python -m oj.rag_sync)."""

import os, sys, time
from pathlib import Path
from . import db, rag

db.init_db()
t = time.time()
with db.SessionLocal() as s:
    ps = s.query(db.Problem).all()
    n, m = rag.index_problems(ps, replace_all=True)
k = rag.index_knowledge(
    Path(os.environ.get("OJ_HOME", Path.home() / "guidelet-oj")) / "data/rag/source/cpalgo_chunks.jsonl"
)
print(f"đã lập chỉ mục {n} đề, {m} lời giải, {k} đoạn bài giảng trong {time.time() - t:.0f} s")
