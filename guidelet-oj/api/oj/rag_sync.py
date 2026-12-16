"""Lập lại toàn bộ chỉ mục RAG từ CSDL guidelet-oj. Chạy: bin/guidelet-oj rag-sync (hoặc python -m oj.rag_sync)."""

import time

from . import db, rag
from .config import RAG_SOURCE

db.init_db()
t = time.time()
with db.SessionLocal() as s:
    ps = s.query(db.Problem).all()
    n, m = rag.index_problems(ps, replace_all=True)
k = rag.index_knowledge(RAG_SOURCE)
print(f"đã lập chỉ mục {n} đề, {m} lời giải, {k} đoạn bài giảng trong {time.time() - t:.0f} s")
