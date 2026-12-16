"""Gọi máy chấm testgen. Chạy thử dùng /evaluate (đồng bộ, có stdout); nộp bài dùng /operations (hàng đợi)."""

import json
import logging
import queue
import threading
import time
import urllib.error
import urllib.request

from . import db
from .config import JUDGE_WORKERS, TESTGEN_URL, judge_key

log = logging.getLogger("oj.judge")
LANGS = {"cpp17": "C++17", "cpp20": "C++20", "c": "C", "python3": "Python 3", "java": "Java"}
MAX_TESTS, MAX_BYTES = 200, 12 * 1024 * 1024
ORDER = ["CE", "WA", "RE", "TLE", "MLE"]


def _call(method, path, body=None, timeout=120):
    key = judge_key()
    req = urllib.request.Request(
        TESTGEN_URL + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", "X-API-Key": key, "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def evaluate(language, source, tests, time_limit_ms=2000, memory_limit_mb=256, checker="TOKEN", retries=20):
    """tests: [(id, input, expected)]. Thử lại khi máy chấm bận (503)."""
    body = {
        "mode": "ONLINE_JUDGE",
        "language": language,
        "source": source,
        "timeLimitMs": time_limit_ms,
        "memoryLimitMb": memory_limit_mb,
        "checkerType": checker,
        "tests": [{"id": i, "input_text": a, "expected_output": b} for i, a, b in tests],
    }
    for k in range(retries):
        try:
            return _call("POST", "/v1/judge/evaluate", body, timeout=300)
        except urllib.error.HTTPError as e:
            if e.code == 503 and k < retries - 1:
                time.sleep(2)
                continue
            raise RuntimeError(f"máy chấm trả {e.code}: {e.read()[:300].decode('utf8', 'replace')}")


def run_operation(body, timeout=1800, on_progress=None):
    """on_progress(list) được gọi mỗi khi máy chấm báo thêm test đã chấm xong (testgen >= 03/12/2026)."""
    op = _call("POST", "/v1/judge/operations", body)
    t0, seen = time.time(), 0
    while time.time() - t0 < timeout:
        st = _call("GET", f"/v1/judge/operations/{op['operation_id']}")
        if st["status"] == "completed":
            return st["result"]
        if st["status"] in ("failed", "canceled"):
            raise RuntimeError(st.get("error") or st["status"])
        prog = st.get("progress") or []
        if on_progress and len(prog) > seen:
            seen = len(prog)
            on_progress(prog)
        time.sleep(0.6)
    raise RuntimeError("quá thời gian chờ máy chấm")


def judge_submission(sub_id):
    from . import feedback

    with db.SessionLocal() as s:
        sub = s.get(db.Submission, sub_id)
        p = s.get(db.Problem, sub.problem_id)
        tests = s.query(db.Testcase).filter_by(problem_id=p.id).order_by(db.Testcase.ordinal).all()
        tests = [(t.ordinal, t.input_text, t.expected_output) for t in tests]
        sub.status = "judging"
        sub.feedback = None
        sub.quality = None
        sub.diagnosis = None
        s.commit()
        lang, src, tl, ml, chk = sub.language, sub.source, p.time_limit_ms, p.memory_limit_mb, p.checker
    results, ce = [], None
    try:
        batches, cur, size = [], [], 0
        for t in tests:
            sz = len(t[1].encode()) + len(t[2].encode())
            if cur and (len(cur) >= MAX_TESTS or size + sz > MAX_BYTES):
                batches.append(cur)
                cur, size = [], 0
            cur.append(t)
            size += sz
        if cur:
            batches.append(cur)
        for batch in batches:
            body = {
                "mode": "ONLINE_JUDGE",
                "language": lang,
                "source": src,
                "timeLimitMs": tl,
                "memoryLimitMb": ml,
                "checkerType": chk,
                "tests": [{"id": str(o), "input_text": a, "expected_output": b} for o, a, b in batch],
            }
            done_before = list(results)

            def live(prog, done_before=done_before):
                part = done_before + [
                    {
                        "test": int(x["id"]),
                        "verdict": x["verdict"],
                        "ms": x.get("elapsedMs") or 0,
                        "kb": x.get("memoryKb") or 0,
                    }
                    for x in prog
                ]
                with db.SessionLocal() as s2:
                    x = s2.get(db.Submission, sub_id)
                    x.results = part
                    x.passed = sum(t["verdict"] == "AC" for t in part)
                    x.max_ms = max([t["ms"] for t in part] or [0])
                    x.max_kb = max([t["kb"] for t in part] or [0])
                    s2.commit()

            r = run_operation(body, on_progress=live)
            if r.get("compileError"):
                ce = r["compileError"]
                break
            for x in r["results"]:
                results.append(
                    {
                        "test": int(x["id"]),
                        "verdict": x["verdict"],
                        "ms": x.get("elapsedMs", 0),
                        "kb": x.get("memoryKb") or 0,
                    }
                )
            if any(x["verdict"] != "AC" for x in r["results"]):
                break  # dừng sau lô có test sai
        with db.SessionLocal() as s:
            sub = s.get(db.Submission, sub_id)
            sub.results = results
            sub.compile_error = ce
            sub.total = len(tests)
            sub.passed = sum(r["verdict"] == "AC" for r in results)
            sub.max_ms = max([r["ms"] for r in results] or [0])
            sub.max_kb = max([r["kb"] for r in results] or [0])
            if ce:
                sub.verdict = "CE"
            else:
                bad = next((r["verdict"] for r in results if r["verdict"] != "AC"), None)
                sub.verdict = bad or ("AC" if sub.passed == len(tests) else "WA")
            sub.status = "done"
            sub.finished_at = time.time()
            feedback.finish_judging(s, sub)
            uid, pid, v = sub.user_id, sub.problem_id, sub.verdict
        if v in ("WA", "TLE", "MLE", "RE"):
            from . import policy_log

            policy_log.proactive_on_failure(uid, pid, sub_id, v)
    except Exception as e:  # lỗi hạ tầng: không đổ lỗi cho người nộp
        log.exception("judge %s", sub_id)
        with db.SessionLocal() as s:
            sub = s.get(db.Submission, sub_id)
            sub.status = "error"
            sub.error = str(e)[:500]
            sub.verdict = "IE"
            s.commit()


_q: "queue.Queue[str]" = queue.Queue()


def enqueue(sub_id):
    _q.put(sub_id)


def _worker():
    while True:
        sid = _q.get()
        try:
            judge_submission(sid)
        finally:
            _q.task_done()


def start_workers():
    for i in range(JUDGE_WORKERS):
        threading.Thread(target=_worker, name=f"judge-{i}", daemon=True).start()
    with db.SessionLocal() as s:  # chấm lại bài còn dở khi khởi động lại
        for sub in s.query(db.Submission).filter(db.Submission.status.in_(["queued", "judging"])).all():
            sub.status = "queued"
            enqueue(sub.id)
        s.commit()
