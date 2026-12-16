"""Phản hồi sau khi chấm, qua một worker riêng."""

import logging
import queue
import threading
import time

from sqlalchemy import or_

from . import agent, db, hint, hint_routing, learner, quality, scales
from .config import env_flag

log = logging.getLogger(__name__)
FAIL = {"WA", "TLE", "MLE", "RE"}
_jobs = queue.Queue(maxsize=20)
_admission = threading.Lock()
_started = False


def enabled():
    return env_flag("OJ_AUTO_FEEDBACK") and db.get_setting("auto_feedback", "1") == "1"


def result(status, *, created_at=None, text=None, meta=None):
    meta = meta or {}
    return {
        "status": status,
        "hint": text,
        "served_by": meta.get("served_by"),
        "fallback_reason": meta.get("fallback_reason"),
        "latency_s": meta.get("latency_s"),
        "level": "L1",
        "created_at": time.time() if created_at is None else created_at,
    }


def finish_judging(s, sub):
    """Commit verdict and feedback state together before making the job visible."""
    with _admission:
        try:
            status = "none"
            if sub.verdict in FAIL | {"AC", "CE"} and enabled():
                previous = db.Submission.feedback
                with s.no_autoflush:
                    recent = (
                        s.query(db.Submission.id)
                        .filter(
                            db.Submission.user_id == sub.user_id,
                            db.Submission.id != sub.id,
                            db.Submission.finished_at >= time.time() - 3600,
                            or_(
                                previous["status"].as_string().in_(["pending", "ready", "error"]),
                                previous["auto_processed"].as_boolean().is_(True),
                            ),
                        )
                        .limit(20)
                        .count()
                    )
                status = "skipped_limit" if recent >= 20 else "skipped_busy" if _jobs.full() else "pending"
            sub.feedback = result(status)
        except Exception:
            log.exception("feedback admission %s", sub.id)
            sub.feedback = result("error")
        s.commit()
        if sub.feedback["status"] == "pending":
            _jobs.put_nowait((sub.id, sub.finished_at))


def _pending(sub, stamp):
    return (
        sub is not None
        and sub.status == "done"
        and sub.finished_at == stamp
        and (sub.feedback or {}).get("status") == "pending"
    )


def process(sid, stamp):
    with db.SessionLocal() as s:
        sub = s.get(db.Submission, sid)
        if not _pending(sub, stamp):
            return
        user = s.get(db.User, sub.user_id)
        problem = s.get(db.Problem, sub.problem_id)
    created_at = sub.feedback["created_at"]
    if not enabled():
        _complete(sid, stamp, result("none", created_at=created_at))
        return

    estimate = None
    try:
        estimate, _ = learner.level_summary(sub.user_id, submitted_at=sub.created_at)
    except Exception:
        log.exception("automatic learner summary %s", sid)
    assessment = None
    try:
        if sub.source.strip() and quality.enabled():
            assessment = quality.evaluate(sub.source, sub.language, problem)
    except Exception:
        log.exception("automatic quality %s", sid)

    diagnosis, knowledge = None, None
    try:
        if sub.source.strip():
            diagnosis = scales.diagnose(sub, assessment)
            knowledge = scales.knowledge(sub.user_id, through=sub.created_at, current=(sub.id, diagnosis))
    except Exception:
        log.exception("submission diagnosis %s", sid)
        diagnosis = scales.unknown_diagnosis(sub)
        knowledge = {"level": None, "n_defined": 0}

    text, meta, saved = None, {"served_by": "agent", "fallback_reason": None}, None
    if sub.verdict in FAIL:
        try:
            # Detached here. The existing completion transaction still owns persistence.
            if assessment is not None:
                sub.quality = assessment
            text, meta = hint.answer(
                user,
                problem,
                sub.source,
                sub.language,
                1,
                "hoc",
                lambda *_: None,
                lambda: None,
                submission=sub,
                grounded=True,
                record=False,
            )
            saved = hint_routing.basis(text, meta, sub.source, 1, sid)
            text = agent.guard_grounded(saved["text"], 1) if saved else None
        except Exception:
            log.exception("automatic hint %s", sid)
            meta = {"served_by": "agent", "fallback_reason": "m2_error", "latency_s": None}
    if not saved:
        meta = {**meta, "served_by": "agent"}
    bad = next((test["test"] for test in sub.results if test["verdict"] != "AC"), None)
    report = {
        "verdict": sub.verdict,
        "passed": sub.passed,
        "total": sub.total,
        "first_failed_test": bad,
        "learner": estimate,
        "has_hint": sub.verdict in FAIL,
        "diagnosis": scales.public_diagnosis(diagnosis),
        "knowledge": knowledge,
        "hint_unavailable": hint_routing.NO_BASIS if sub.verdict in FAIL and not text else None,
    }
    try:
        report["wording"] = agent.submission_wording(report, text is not None, assessment)
    except Exception:
        log.exception("automatic summary wording %s", sid)

    if not enabled():
        _complete(sid, stamp, result("none", created_at=created_at))
        return
    status = "ready" if text else "error" if meta.get("fallback_reason") == "m2_error" else "none"
    value = result(status, created_at=created_at, text=text, meta=meta)
    if text and meta.get("explanation_id"):
        value["explanation_id"] = meta["explanation_id"]
    value["report"] = report
    value["auto_processed"] = True
    if _complete(sid, stamp, value, assessment=assessment, diagnosis=diagnosis, saved=saved, sub=sub):
        kind = "hint_m2_auto" if report["has_hint"] else "submission_report"
        hint.trajectory(
            user, problem, "hoc", 1 if report["has_hint"] else 0, meta, text, submission=sub, kind=kind
        )


def _complete(sid, stamp, value, *, assessment=None, diagnosis=None, saved=None, sub=None):
    with db.thread_lock, db.SessionLocal() as s:
        count = (
            s.query(db.Submission)
            .filter(
                db.Submission.id == sid,
                db.Submission.status == "done",
                db.Submission.finished_at == stamp,
                db.Submission.feedback["status"].as_string() == "pending",
            )
            .update(
                {
                    db.Submission.feedback: value,
                    db.Submission.quality: assessment,
                    db.Submission.diagnosis: diagnosis,
                }
            )
        )
        if count and sub is not None and value.get("report"):
            thread = (
                s.query(db.Thread)
                .filter_by(user_id=sub.user_id, problem_id=sub.problem_id, kind="solve")
                .first()
            )
            if thread is None:
                thread = db.Thread(user_id=sub.user_id, problem_id=sub.problem_id, kind="solve", messages=[])
                s.add(thread)
            if sub.created_at <= (thread.cleared_at or 0):
                s.commit()
                return True
            if not any(entry.get("submission_report") == sid for entry in thread.messages):
                thread.messages = thread.messages + [
                    {
                        "role": "assistant",
                        "content": "Phản hồi sau khi nộp bài",
                        "at": time.time(),
                        "submission_report": sid,
                    }
                ]
            if saved:
                previous = (thread.last_hint or {}).get("submission_id")
                previous_sub = s.get(db.Submission, previous) if previous else None
                if not previous_sub or previous_sub.created_at <= sub.created_at:
                    thread.last_hint = saved
            thread.updated_at = time.time()
        s.commit()
        return bool(count)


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
            for sub in s.query(db.Submission).filter(
                db.Submission.feedback["status"].as_string() == "pending"
            ):
                sub.feedback = result("error", created_at=sub.feedback["created_at"])
            s.commit()
        threading.Thread(target=_worker, name="auto-feedback", daemon=True).start()
        _started = True
