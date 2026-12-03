"""Phản hồi L1 sau khi chấm, qua một worker riêng."""
import logging
import os
import queue
import threading
import time
from types import SimpleNamespace

from . import agent, db, hint

log = logging.getLogger(__name__)
FAIL = {"WA", "TLE", "MLE", "RE"}
_jobs = queue.Queue(maxsize=20)
_admission = threading.Lock()
_started = False


def enabled():
    return os.environ.get("OJ_AUTO_FEEDBACK", "1") == "1" and db.get_setting("auto_feedback", "1") == "1"


def result(status, *, created_at=None, text=None, meta=None):
    meta = meta or {}
    return {"status": status, "hint": text, "served_by": meta.get("served_by"),
            "fallback_reason": meta.get("fallback_reason"), "latency_s": meta.get("latency_s"),
            "level": "L1", "created_at": time.time() if created_at is None else created_at}


def finish_judging(s, sub):
    """Commit verdict and feedback state together before making the job visible."""
    with _admission:
        try:
            status = "none"
            if sub.verdict in FAIL and enabled():
                previous = db.Submission.feedback
                recent = s.query(db.Submission.id).filter(
                    db.Submission.user_id == sub.user_id,
                    db.Submission.id != sub.id,
                    db.Submission.finished_at >= time.time() - 3600,
                    previous["status"].as_string().in_(["pending", "ready", "error"]),
                ).limit(20).count()
                status = "skipped_limit" if recent >= 20 else "skipped_busy" if _jobs.full() else "pending"
            sub.feedback = result(status)
        except Exception:
            log.exception("feedback admission %s", sub.id)
            sub.feedback = result("error")
        s.commit()
        if sub.feedback["status"] == "pending":
            _jobs.put_nowait((sub.id, sub.finished_at))


def _pending(sub, stamp):
    return (sub is not None and sub.status == "done" and sub.finished_at == stamp
            and (sub.feedback or {}).get("status") == "pending")


def process(sid, stamp):
    with db.SessionLocal() as s:
        sub = s.get(db.Submission, sid)
        if not _pending(sub, stamp):
            return
        user = s.get(db.User, sub.user_id)
        problem = s.get(db.Problem, sub.problem_id)
    created_at = sub.feedback["created_at"]
    try:
        if not enabled():
            value = result("none", created_at=created_at)
        else:
            def emit(event, data):
                pass

            def fallback():
                bad = next((test["test"] for test in sub.results if test["verdict"] != "AC"), None)
                summary = f"Kết quả nộp: {sub.verdict}, qua {sub.passed}/{sub.total} test."
                if bad is not None:
                    summary += f" Test ẩn sai đầu tiên: #{bad}."
                message = summary + " Cho mình một gợi ý mức 1 để tự tìm lỗi, chưa đưa cách sửa hay lời giải."
                try:
                    return agent.run(user, problem, SimpleNamespace(messages=[]), message, sub.source,
                                     sub.language, "hoc", 1, emit, submission=sub)
                except Exception:
                    log.exception("automatic feedback fallback %s", sid)
                    return None

            text, meta = hint.answer(user, problem, sub.source, sub.language, 1, "hoc", emit,
                                     fallback, submission=sub)
            value = result("ready" if text else "error", created_at=created_at, text=text, meta=meta)
            if not enabled():
                value = result("none", created_at=created_at)
    except Exception:
        log.exception("automatic feedback %s", sid)
        value = result("error", created_at=created_at)
    _complete(sid, stamp, value)


def _complete(sid, stamp, value):
    with db.SessionLocal() as s:
        # Conditional update prevents a stale result from overwriting a rejudged submission.
        s.query(db.Submission).filter(
            db.Submission.id == sid, db.Submission.status == "done", db.Submission.finished_at == stamp,
            db.Submission.feedback["status"].as_string() == "pending",
        ).update({db.Submission.feedback: value})
        s.commit()


def _worker():
    while True:
        job = _jobs.get()
        try:
            process(*job)
        except Exception:
            log.exception("feedback worker %s", job[0])
            try:
                _complete(*job, result("error"))
            except Exception:
                log.exception("could not save feedback error %s", job[0])
        finally:
            _jobs.task_done()


def start():
    global _started
    with _admission:
        if _started:
            return
        with db.SessionLocal() as s:
            for sub in s.query(db.Submission).filter(db.Submission.feedback["status"].as_string() == "pending"):
                sub.feedback = result("error", created_at=sub.feedback["created_at"])
            s.commit()
        threading.Thread(target=_worker, name="auto-feedback", daemon=True).start()
        _started = True
