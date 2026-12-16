"""Client gọi service guidelet-rag (127.0.0.1:8120). Lỗi RAG không làm hỏng chức năng chính: trả rỗng và ghi log."""

import json, logging, os, threading, urllib.request
from . import db

log = logging.getLogger("oj.rag")
URL = os.environ.get("OJ_RAG_URL", "http://127.0.0.1:8120")
CPALGO = "https://cp-algorithms.com/"


def _post(path, body, timeout=60):
    req = urllib.request.Request(
        URL + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def search(
    collection, query, instruct, k=8, user_id=None, exclude=(), min_rating=None, max_rating=None, rerank=False
):
    try:
        return _post(
            "/search",
            {
                "collection": collection,
                "query": query[:20000],
                "instruct": instruct,
                "k": k,
                "user_id": user_id,
                "exclude": list(exclude),
                "min_rating": min_rating,
                "max_rating": max_rating,
                "rerank": rerank,
            },
            timeout=30,
        )["results"]
    except Exception as e:
        log.warning("rag search lỗi: %s", e)
        return []


def problem_text(p):
    st = (p.statement or {}).get("en") or (p.statement or {}).get("vi") or {}
    title = p.title_en or p.title_vi
    return (
        f"{title}\n\n{st.get('legend', '')}\n\nInput\n{st.get('input', '')}\n\nOutput\n{st.get('output', '')}"
    )


def problem_meta(p):
    return {
        "slug": p.slug,
        "title": p.title_vi or p.title_en,
        "rating": p.rating,
        "tags": p.tags,
        "visibility": p.visibility,
        "owner_id": p.owner_id,
        "status": p.status,
    }


def index_problems(ps, replace_all=False):
    items = [{"key": p.slug, "text": problem_text(p), "meta": problem_meta(p)} for p in ps]
    sols = [
        {"key": p.slug, "text": p.ref_source[:20000], "meta": problem_meta(p)} for p in ps if p.ref_source
    ]
    for i in range(0, max(len(items), 1), 64):
        _post(
            "/upsert",
            {"collection": "problems", "items": items[i : i + 64], "replace_all": replace_all and i == 0},
            timeout=600,
        )
    for i in range(0, max(len(sols), 1), 64):
        _post(
            "/upsert",
            {"collection": "solutions", "items": sols[i : i + 64], "replace_all": replace_all and i == 0},
            timeout=600,
        )
    return len(items), len(sols)


def index_problem_async(pid):
    def run():
        try:
            with db.SessionLocal() as s:
                p = s.get(db.Problem, pid)
                if p:
                    index_problems([p])
        except Exception as e:
            log.warning("rag index %s lỗi: %s", pid, e)

    threading.Thread(target=run, daemon=True).start()


def index_knowledge(path):
    rows = [json.loads(l) for l in open(path)]
    items = [
        {
            "key": r["chunk_id"],
            "text": r["text"],
            "meta": {
                "article": r["article"],
                "title": r["title"],
                "section": r["section"],
                "url": CPALGO + r["article"] + ".html",
                "license": "CC BY-SA 4.0 · cp-algorithms",
                "_text": r["text"],
            },
        }
        for r in rows
    ]
    for i in range(0, len(items), 64):
        _post(
            "/upsert",
            {"collection": "knowledge", "items": items[i : i + 64], "replace_all": i == 0},
            timeout=600,
        )
    return len(items)


def knowledge(query, k=4):
    out = []
    for r in search("knowledge", query, "knowledge", k=k, rerank=True):
        m = r["meta"]
        out.append(
            {
                "title": f"{m['title']} — {m['section']}",
                "url": m["url"],
                "score": r["score"],
                "license": m["license"],
                "key": r["key"],
            }
        )
    return out


def duplicate(text, user_id=None, exclude=()):
    """Gợi ý (không chặn): đề hạng 1 đủ giống và tách biệt hạng 2. Ngưỡng hiệu chỉnh trên bộ đo T1 ngày 03/12."""
    rs = search("problems", text, "duplicate", k=2, user_id=user_id, exclude=exclude)
    if not rs:
        return None
    gap = rs[0]["score"] - (rs[1]["score"] if len(rs) > 1 else 0)
    if rs[0]["score"] >= 0.92 and gap >= 0.03:
        return {"slug": rs[0]["meta"]["slug"], "title": rs[0]["meta"]["title"], "similarity": rs[0]["score"]}
    return None
