"""Khu quản trị: chỉ tài khoản ADMIN. Mọi thao tác thay đổi đều ghi vào audit_log."""

import json
import logging
import os
import secrets
import time
import urllib.request
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func

from . import approach, build, db, feedback, hint_routing, judge, quality, rag, xai
from .auth import _hash, current_user
from .config import DATA, MODEL, OLLAMA_URL, TESTGEN_URL, env_flag
from .static_files import resolve_inside
from .submission import _sub

router = APIRouter(prefix="/api/admin", tags=["admin"])
ASIDE = DATA / "aside"
ASIDE.mkdir(parents=True, exist_ok=True)


def _aside_file(name: str) -> Path:
    if "/" in name or "\\" in name:
        raise HTTPException(422, "Tên bản sao lưu không hợp lệ")
    path = resolve_inside(ASIDE, name)
    if path is None:
        raise HTTPException(422, "Tên bản sao lưu không hợp lệ")
    return path


def admin(u=Depends(current_user)):
    if u.role != "ADMIN":
        raise HTTPException(403, "Chỉ quản trị viên được vào khu này")
    return u


def audit(u, action, target="", **detail):
    with db.SessionLocal() as s:
        s.add(db.AuditLog(actor_id=u.id, actor=u.username, action=action, target=target, detail=detail))
        s.commit()


def _ping(url, timeout=4):
    t = time.time()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            ok = r.status < 400
    except (OSError, ValueError) as e:
        logging.getLogger(__name__).warning("Kiểm tra dịch vụ phụ thuộc thất bại: %s", type(e).__name__)
        return {"ok": False, "error": str(e)[:120]}
    return {"ok": ok, "ms": int((time.time() - t) * 1000)}


# ---------- tổng quan ----------
@router.get("/overview")
def overview(u=Depends(admin)):
    day = time.time() - 86400
    with db.SessionLocal() as s:
        c = lambda q: q.scalar() or 0
        out = {
            "users": c(s.query(func.count(db.User.id))),
            "users_7d": c(
                s.query(func.count(db.User.id)).filter(db.User.created_at > time.time() - 7 * 86400)
            ),
            "admins": c(s.query(func.count(db.User.id)).filter(db.User.role == "ADMIN")),
            "problems_public": c(
                s.query(func.count(db.Problem.id)).filter(db.Problem.visibility == "public")
            ),
            "problems_private": c(
                s.query(func.count(db.Problem.id)).filter(db.Problem.visibility == "private")
            ),
            "problems_hidden": c(
                s.query(func.count(db.Problem.id)).filter(db.Problem.visibility == "hidden")
            ),
            "problems_building": c(
                s.query(func.count(db.Problem.id)).filter(db.Problem.status == "building")
            ),
            "subs_24h": c(s.query(func.count(db.Submission.id)).filter(db.Submission.created_at > day)),
            "ac_24h": c(
                s.query(func.count(db.Submission.id)).filter(
                    db.Submission.created_at > day, db.Submission.verdict == "AC"
                )
            ),
            "queue": c(
                s.query(func.count(db.Submission.id)).filter(db.Submission.status.in_(["queued", "judging"]))
            ),
            "judge_errors_24h": c(
                s.query(func.count(db.Submission.id)).filter(
                    db.Submission.created_at > day, db.Submission.status == "error"
                )
            ),
            "threads": c(s.query(func.count(db.Thread.id))),
        }
        by_v = dict(
            s.query(db.Submission.verdict, func.count(db.Submission.id))
            .filter(db.Submission.created_at > day)
            .group_by(db.Submission.verdict)
            .all()
        )
        out["verdicts_24h"] = {k or "…": v for k, v in by_v.items()}
    tj = sorted((DATA / "trajectories").glob("*.jsonl"))
    out["trajectories_today"] = (
        sum(1 for _ in open(tj[-1])) if tj and tj[-1].name.startswith(time.strftime("%Y-%m-%d")) else 0
    )
    out["services"] = {
        "testgen": _ping(TESTGEN_URL + "/healthz"),
        "codegen": _ping("http://127.0.0.1:8090/healthz"),
        "ollama": _ping(OLLAMA_URL + "/api/tags"),
    }
    out["model"] = MODEL
    return out


# ---------- người dùng ----------
@router.get("/users")
def users(u=Depends(admin)):
    with db.SessionLocal() as s:
        subs = dict(
            s.query(db.Submission.user_id, func.count(db.Submission.id)).group_by(db.Submission.user_id).all()
        )
        acs = dict(
            s.query(db.Submission.user_id, func.count(func.distinct(db.Submission.problem_id)))
            .filter(db.Submission.verdict == "AC")
            .group_by(db.Submission.user_id)
            .all()
        )
        last = dict(
            s.query(db.Submission.user_id, func.max(db.Submission.created_at))
            .group_by(db.Submission.user_id)
            .all()
        )
        from . import learner

        lv = {x.id: learner.assess(x.id, k=0) for x in s.query(db.User)}
        return [
            {
                "id": x.id,
                "username": x.username,
                "level": lv[x.id]["level"],
                "level_name": lv[x.id]["level_name"],
                "theta": lv[x.id]["theta"],
                "theta_sd": lv[x.id]["theta_sd"],
                "level_obs": lv[x.id]["n_obs"],
                "display_name": x.display_name,
                "role": x.role,
                "active": x.active,
                "consent_training": x.consent_training,
                "created_at": x.created_at,
                "submissions": subs.get(x.id, 0),
                "solved": acs.get(x.id, 0),
                "last_submission": last.get(x.id),
                "must_change_password": x.must_change_password,
            }
            for x in s.query(db.User).order_by(db.User.created_at)
        ]


class UserPatch(BaseModel):
    role: str | None = Field(default=None, pattern="^(USER|ADMIN)$")
    active: bool | None = None
    display_name: str | None = Field(default=None, max_length=80)


@router.patch("/users/{uid}")
def patch_user(uid: str, r: UserPatch, u=Depends(admin)):
    with db.SessionLocal() as s:
        x = s.get(db.User, uid)
        if not x:
            raise HTTPException(404, "Không có người dùng này")
        if x.id == u.id and (r.role == "USER" or r.active is False):
            raise HTTPException(400, "Không thể tự hạ quyền hoặc tự khoá tài khoản của mình")
        ch = {k: v for k, v in r.model_dump().items() if v is not None}
        for k, v in ch.items():
            setattr(x, k, v)
        if r.active is False:
            s.query(db.Session).filter_by(user_id=x.id).delete()
        s.commit()
        audit(u, "user.update", x.username, **ch)
        return {"ok": True}


@router.post("/users/{uid}/reset-password")
def reset_password(uid: str, u=Depends(admin)):
    with db.SessionLocal() as s:
        x = s.get(db.User, uid)
        if not x:
            raise HTTPException(404, "Không có người dùng này")
        tmp = secrets.token_urlsafe(9)
        x.password_hash = _hash(tmp)
        x.must_change_password = True
        s.query(db.Session).filter_by(user_id=x.id).delete()
        s.commit()
    audit(u, "user.reset_password", x.username)
    return {"temporary_password": tmp}  # chỉ hiện một lần cho admin; không lưu dạng rõ ở đâu


# ---------- đề ----------
def _prob_admin(p, owners):
    return {
        "id": p.id,
        "slug": p.slug,
        "title": p.title_vi or p.title_en,
        "rating": p.rating,
        "tags": p.tags,
        "visibility": p.visibility,
        "status": p.status,
        "status_note": p.status_note,
        "source_kind": p.source_kind,
        "owner": owners.get(p.owner_id),
        "n_tests": p.n_tests,
        "has_reference": bool(p.ref_source),
        "created_at": p.created_at,
        "translated": bool((p.statement or {}).get("vi")),
    }


@router.get("/problems")
def problems(u=Depends(admin)):
    with db.SessionLocal() as s:
        owners = {x.id: x.username for x in s.query(db.User)}
        tried = dict(
            s.query(db.Submission.problem_id, func.count(db.Submission.id))
            .group_by(db.Submission.problem_id)
            .all()
        )
        acs = dict(
            s.query(db.Submission.problem_id, func.count(db.Submission.id))
            .filter_by(verdict="AC")
            .group_by(db.Submission.problem_id)
            .all()
        )
        out = []
        for p in s.query(db.Problem).order_by(db.Problem.created_at.desc()):
            d = _prob_admin(p, owners)
            d["submissions"] = tried.get(p.id, 0)
            d["ac"] = acs.get(p.id, 0)
            out.append(d)
        return out


def _get(s, slug):
    p = s.query(db.Problem).filter_by(slug=slug).first()
    if not p:
        raise HTTPException(404, "Không có đề này")
    return p


@router.get("/problems/{slug}")
def problem(slug: str, u=Depends(admin)):
    with db.SessionLocal() as s:
        p = _get(s, slug)
        owners = {x.id: x.username for x in s.query(db.User)}
        tests = s.query(db.Testcase).filter_by(problem_id=p.id).order_by(db.Testcase.ordinal).all()
        d = _prob_admin(p, owners)
        d.update(
            {
                "title_vi": p.title_vi,
                "title_en": p.title_en,
                "statement": p.statement,
                "samples": p.samples,
                "time_limit_ms": p.time_limit_ms,
                "memory_limit_mb": p.memory_limit_mb,
                "checker": p.checker,
                "source_note": p.source_note,
                "source_url": p.source_url,
                "license": p.license,
                "ref_language": p.ref_language,
                "ref_source": p.ref_source,
                "tests": [
                    {
                        "ordinal": t.ordinal,
                        "input_size": len(t.input_text),
                        "output_size": len(t.expected_output),
                        "input_head": t.input_text[:200],
                        "output_head": t.expected_output[:200],
                    }
                    for t in tests
                ],
            }
        )
        return d


class ProblemPatch(BaseModel):
    title_vi: str | None = None
    title_en: str | None = None
    statement: dict | None = None
    samples: list[dict] | None = None
    tags: list[str] | None = None
    rating: int | None = None
    time_limit_ms: int | None = Field(default=None, ge=100, le=20000)
    memory_limit_mb: int | None = Field(default=None, ge=16, le=2048)
    checker: str | None = Field(default=None, pattern="^(TOKEN|EXACT|CASE_INSENSITIVE_TOKEN)$")
    visibility: str | None = Field(default=None, pattern="^(public|private|hidden)$")
    source_note: str | None = None
    ref_language: str | None = None
    ref_source: str | None = None


@router.patch("/problems/{slug}")
def patch_problem(slug: str, r: ProblemPatch, u=Depends(admin)):
    ch = r.model_dump(exclude_unset=True)
    with db.SessionLocal() as s:
        p = _get(s, slug)
        for k, v in ch.items():
            setattr(p, k, v)
        s.commit()
    with db.SessionLocal() as s:
        rag.index_problem_async(_get(s, slug).id)
    audit(u, "problem.update", slug, fields=sorted(ch))
    return {"ok": True}


@router.get("/problems/{slug}/tests/{ordinal}")
def get_test(slug: str, ordinal: int, u=Depends(admin)):
    with db.SessionLocal() as s:
        p = _get(s, slug)
        t = s.query(db.Testcase).filter_by(problem_id=p.id, ordinal=ordinal).first()
        if not t:
            raise HTTPException(404, "Không có test này")
        cut = 200_000
        return {
            "ordinal": t.ordinal,
            "input": t.input_text[:cut],
            "output": t.expected_output[:cut],
            "truncated": len(t.input_text) > cut or len(t.expected_output) > cut,
        }


class NewTest(BaseModel):
    input: str = Field(max_length=8_000_000)
    output: str | None = Field(default=None, max_length=8_000_000)


@router.post("/problems/{slug}/tests")
def add_test(slug: str, r: NewTest, u=Depends(admin)):
    with db.SessionLocal() as s:
        p = _get(s, slug)
        out = r.output
        if out is None:  # sinh output bằng lời giải tham chiếu
            if not p.ref_source:
                raise HTTPException(422, "Đề chưa có lời giải tham chiếu; hãy nhập output")
            res = judge.evaluate(
                p.ref_language, p.ref_source, [("x", r.input, "")], p.time_limit_ms * 3, p.memory_limit_mb
            )
            x = (res.get("results") or [{}])[0]
            if res.get("compileError") or x.get("verdict") not in ("AC", "WA"):
                raise HTTPException(422, "Lời giải tham chiếu không chạy được trên input này")
            out = x.get("stdout") or ""
        n = (s.query(func.max(db.Testcase.ordinal)).filter_by(problem_id=p.id).scalar() or 0) + 1
        s.add(db.Testcase(problem_id=p.id, ordinal=n, input_text=r.input, expected_output=out))
        p.n_tests = n
        s.commit()
    audit(u, "test.add", f"{slug}#{n}")
    return {"ordinal": n}


@router.delete("/problems/{slug}/tests/{ordinal}")
def delete_test(slug: str, ordinal: int, u=Depends(admin)):
    with db.SessionLocal() as s:
        p = _get(s, slug)
        t = s.query(db.Testcase).filter_by(problem_id=p.id, ordinal=ordinal).first()
        if not t:
            raise HTTPException(404, "Không có test này")
        aside = _aside_file(f"test-{slug}-{ordinal}-{int(time.time())}.json")
        aside.write_text(json.dumps({"input": t.input_text, "output": t.expected_output}))
        s.delete(t)
        s.flush()
        for k, x in enumerate(
            s.query(db.Testcase).filter_by(problem_id=p.id).order_by(db.Testcase.ordinal), 1
        ):
            x.ordinal = k
        p.n_tests = s.query(func.count(db.Testcase.id)).filter_by(problem_id=p.id).scalar()
        s.commit()
    audit(u, "test.delete", f"{slug}#{ordinal}")
    return {"ok": True}


@router.post("/problems/{slug}/check-reference")
def check_reference(slug: str, u=Depends(admin)):
    """Chấm lời giải tham chiếu trên toàn bộ test (đồng bộ)."""
    with db.SessionLocal() as s:
        p = _get(s, slug)
        if not p.ref_source:
            raise HTTPException(422, "Đề chưa có lời giải tham chiếu")
        tests = [
            (str(t.ordinal), t.input_text, t.expected_output)
            for t in s.query(db.Testcase).filter_by(problem_id=p.id).order_by(db.Testcase.ordinal)
        ]
    results = []
    for i in range(0, len(tests), 100):
        r = judge.run_operation(
            {
                "mode": "ONLINE_JUDGE",
                "language": p.ref_language,
                "source": p.ref_source,
                "timeLimitMs": p.time_limit_ms,
                "memoryLimitMb": p.memory_limit_mb,
                "checkerType": p.checker,
                "tests": [{"id": a, "input_text": b, "expected_output": c} for a, b, c in tests[i : i + 100]],
            }
        )
        if r.get("compileError"):
            return {"compile_error": r["compileError"][:3000]}
        results += [
            {"test": int(x["id"]), "verdict": x["verdict"], "ms": x.get("elapsedMs")} for x in r["results"]
        ]
    audit(u, "problem.check_reference", slug)
    bad = [x for x in results if x["verdict"] != "AC"]
    return {
        "total": len(results),
        "ac": len(results) - len(bad),
        "bad": bad[:50],
        "max_ms": max([x["ms"] or 0 for x in results] or [0]),
    }


@router.post("/problems/{slug}/rebuild")
def rebuild(slug: str, u=Depends(admin)):
    with db.SessionLocal() as s:
        p = _get(s, slug)
        if p.status == "building":
            raise HTTPException(409, "Đề đang được dựng")
        pid = p.id
    build.start(pid)
    audit(u, "problem.rebuild", slug)
    return {"ok": True}


@router.post("/problems/{slug}/rejudge")
def rejudge_problem(slug: str, u=Depends(admin)):
    with db.SessionLocal() as s:
        p = _get(s, slug)
        ids = [x.id for x in s.query(db.Submission).filter_by(problem_id=p.id)]
        for x in s.query(db.Submission).filter_by(problem_id=p.id):
            x.status = "queued"
            x.feedback = None
            x.quality = None
            x.diagnosis = None
            x.verdict = None
            x.results = []
            x.passed = 0
            x.error = None
            x.compile_error = None
        s.commit()
    for i in ids:
        judge.enqueue(i)
    audit(u, "problem.rejudge", slug, count=len(ids))
    return {"queued": len(ids)}


@router.delete("/problems/{slug}")
def archive_problem(slug: str, u=Depends(admin)):
    """Không xoá hẳn: xuất bản sao ra data/aside và ẩn đề."""
    with db.SessionLocal() as s:
        p = _get(s, slug)
        tests = [
            {"input": t.input_text, "output": t.expected_output}
            for t in s.query(db.Testcase).filter_by(problem_id=p.id).order_by(db.Testcase.ordinal)
        ]
        dump = {c.name: getattr(p, c.name) for c in db.Problem.__table__.columns}
        dump["tests"] = tests
        aside = _aside_file(f"problem-{slug}-{int(time.time())}.json")
        aside.write_text(json.dumps(dump, ensure_ascii=False))
        p.visibility = "hidden"
        s.commit()
        rag.index_problem_async(p.id)
    audit(u, "problem.archive", slug)
    return {"ok": True}


# ---------- bài nộp ----------
@router.get("/submissions")
def submissions(
    user: str | None = None,
    problem: str | None = None,
    verdict: str | None = None,
    limit: int = 200,
    u=Depends(admin),
):
    with db.SessionLocal() as s:
        q = (
            s.query(db.Submission, db.Problem, db.User)
            .join(db.Problem, db.Problem.id == db.Submission.problem_id)
            .join(db.User, db.User.id == db.Submission.user_id)
        )
        if user:
            q = q.filter(db.User.username == user)
        if problem:
            q = q.filter(db.Problem.slug == problem)
        if verdict:
            q = q.filter(db.Submission.verdict == verdict)
        out = []
        for x, p, us in q.order_by(db.Submission.created_at.desc()).limit(min(limit, 1000)):
            d = _sub(x, slug=p.slug, title=p.title_vi or p.title_en)
            d.pop("results")
            d["user"] = us.username
            out.append(d)
        return out


@router.get("/submissions/{sid}")
def submission(sid: str, u=Depends(admin)):
    with db.SessionLocal() as s:
        x = s.get(db.Submission, sid)
        if not x:
            raise HTTPException(404, "Không có bài nộp này")
        p = s.get(db.Problem, x.problem_id)
        us = s.get(db.User, x.user_id)
        d = _sub(x, True, p.title_vi or p.title_en, p.slug)
        d["user"] = us.username
        d["feedback"] = x.feedback
        return d


@router.post("/submissions/{sid}/rejudge")
def rejudge(sid: str, u=Depends(admin)):
    with db.SessionLocal() as s:
        x = s.get(db.Submission, sid)
        if not x:
            raise HTTPException(404, "Không có bài nộp này")
        x.status = "queued"
        x.feedback = None
        x.quality = None
        x.diagnosis = None
        x.verdict = None
        x.results = []
        x.passed = 0
        x.error = None
        x.compile_error = None
        s.commit()
    judge.enqueue(sid)
    audit(u, "submission.rejudge", sid)
    return {"ok": True}


# ---------- trợ lý ----------
@router.get("/threads")
def threads(u=Depends(admin)):
    with db.SessionLocal() as s:
        us = {x.id: x.username for x in s.query(db.User)}
        ps = {p.id: (p.slug, p.title_vi or p.title_en) for p in s.query(db.Problem)}
        return [
            {
                "id": t.id,
                "user": us.get(t.user_id),
                "kind": t.kind,
                "problem": ps.get(t.problem_id, ("", ""))[0],
                "title": (t.title or "Hội thoại") if t.kind == "home" else ps.get(t.problem_id, ("", ""))[1],
                "messages": len(t.messages),
                "hint_level": t.hint_level,
                "updated_at": t.updated_at,
                "last": (t.messages[-1]["content"][:140] if t.messages else ""),
            }
            for t in s.query(db.Thread).order_by(db.Thread.updated_at.desc()).limit(500)
        ]


@router.get("/threads/{tid}")
def thread(tid: str, u=Depends(admin)):
    with db.SessionLocal() as s:
        t = s.get(db.Thread, tid)
        if not t:
            raise HTTPException(404, "Không có hội thoại này")
        return {"id": t.id, "messages": t.messages, "hint_level": t.hint_level}


@router.get("/trajectories")
def trajectories(day: str | None = None, blocked: bool = False, limit: int = 100, u=Depends(admin)):
    files = sorted((DATA / "trajectories").glob("*.jsonl"))
    if not files:
        return {"days": [], "items": []}
    f = DATA / "trajectories" / f"{day}.jsonl" if day else files[-1]
    items = []
    if f.exists():
        for line in f.open():
            t = json.loads(line)
            if blocked and not t.get("final", {}).get("guard_blocked"):
                continue
            tools = [o["tool"] for st in t.get("steps", []) for o in st.get("obs", [])]
            items.append(
                {
                    "id": t["id"],
                    "at": t["created_at"],
                    "problem": t["task"].get("problem"),
                    "mode": t["task"].get("mode"),
                    "steps": len(t.get("steps", [])),
                    "tools": tools,
                    "wall_ms": t.get("wall_ms"),
                    "blocked": t.get("final", {}).get("guard_blocked"),
                    "answer": (t.get("final", {}).get("text") or "")[:300],
                    "consent": t.get("user", {}).get("consent_training"),
                }
            )
    return {"days": [x.stem for x in files], "day": f.stem, "items": items[-limit:][::-1]}


HINT_STATS_BYTES = 1024 * 1024


def hint_stats(now=None):
    now = time.time() if now is None else now
    since = now - 7 * 86400
    day = datetime.fromtimestamp(since).date()
    last_day = datetime.fromtimestamp(now).date()
    served_by, fallback_reason = Counter(), Counter()
    truncated = False
    while day <= last_day:
        path = DATA / "trajectories" / f"{day.isoformat()}.jsonl"
        day += timedelta(days=1)
        try:
            with path.open("rb") as f:
                size = f.seek(0, os.SEEK_END)
                start = max(0, size - HINT_STATS_BYTES)
                if start:
                    truncated = True
                    f.seek(start - 1)
                    if f.read(1) != b"\n":
                        f.readline(HINT_STATS_BYTES)
                else:
                    f.seek(0)
                for line in f.read(max(0, size - f.tell())).splitlines():
                    try:
                        row = json.loads(line)
                        if row["schema"] != "traj/v1" or row["task"]["kind"] not in (
                            "hint_m2",
                            "hint_m2_auto",
                            "hint_text_chat",
                            "approach_hint",
                        ):
                            continue
                        if not since <= row["created_at"] <= now:
                            continue
                        meta = row["meta"]
                        if meta.get("served_by"):
                            served_by[meta["served_by"]] += 1
                            fallback_reason[meta.get("fallback_reason") or "none"] += 1
                    except (ValueError, UnicodeError, KeyError, TypeError, AttributeError):
                        continue
        except FileNotFoundError:
            continue
    return {
        "served_by": dict(served_by),
        "fallback_reason": dict(fallback_reason),
        "truncated": truncated,
        "bytes_per_file": HINT_STATS_BYTES,
    }


@router.get("/hint-stats")
def get_hint_stats(u=Depends(admin)):
    return hint_stats()


@router.get("/auto-feedback")
def get_auto_feedback(u=Depends(admin)):
    return {"enabled": feedback.enabled(), "env_enabled": env_flag("OJ_AUTO_FEEDBACK")}


class FeedbackToggle(BaseModel):
    enabled: bool


@router.post("/auto-feedback")
def set_auto_feedback(r: FeedbackToggle, u=Depends(admin)):
    db.set_setting("auto_feedback", "1" if r.enabled else "0")
    audit(u, "auto_feedback.set", enabled=r.enabled)
    return get_auto_feedback(u)


FEATURES = {
    "text_hint_routing": hint_routing,
    "quality": quality,
    "approach_hint": approach,
    "xai_explain": xai,
}


@router.get("/assistant-features")
def assistant_features(u=Depends(admin)):
    return {
        name: {"enabled": feature.enabled(), "env_enabled": feature.env_enabled()}
        for name, feature in FEATURES.items()
    }


class AssistantFeatureToggle(BaseModel):
    name: str
    enabled: bool


@router.post("/assistant-features")
def set_assistant_feature(r: AssistantFeatureToggle, u=Depends(admin)):
    if r.name not in FEATURES:
        raise HTTPException(422, "Tính năng không hợp lệ")
    db.set_setting(r.name, "1" if r.enabled else "0")
    audit(u, "assistant_feature.set", r.name, enabled=r.enabled)
    return assistant_features(u)


# ---------- model sinh gợi ý ----------
@router.get("/hint-models")
def hint_models(u=Depends(admin)):
    from . import hint

    return hint.status()


class HintPick(BaseModel):
    model: str


@router.post("/hint-models")
def pick_hint_model(r: HintPick, u=Depends(admin)):
    from . import hint

    try:
        st = hint.select(r.model, u.username)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except (OSError, RuntimeError, TypeError, KeyError) as e:
        logging.getLogger(__name__).exception("Không điều khiển được model A6000")
        raise HTTPException(503, f"Đã lưu lựa chọn nhưng chưa điều khiển được A6000: {str(e)[:120]}") from e
    audit(u, "hint_model.select", r.model)
    return st


# ---------- mã mời ----------
@router.get("/invite")
def get_invite(u=Depends(admin)):
    return {"code": db.get_setting("invite_code"), "required": db.get_setting("invite_required", "1") == "1"}


class InvitePatch(BaseModel):
    regenerate: bool = False
    required: bool | None = None


@router.post("/invite")
def set_invite(r: InvitePatch, u=Depends(admin)):
    if r.regenerate or not db.get_setting("invite_code"):
        db.set_setting("invite_code", "-".join(secrets.token_hex(2) for _ in range(3)))
    if r.required is not None:
        db.set_setting("invite_required", "1" if r.required else "0")
    audit(u, "invite.update", "", regenerate=r.regenerate, required=r.required)
    return get_invite(u)


# ---------- nhật ký ----------
@router.get("/audit")
def audit_log(u=Depends(admin)):
    with db.SessionLocal() as s:
        return [
            {"at": a.at, "actor": a.actor, "action": a.action, "target": a.target, "detail": a.detail}
            for a in s.query(db.AuditLog).order_by(db.AuditLog.at.desc()).limit(300)
        ]
