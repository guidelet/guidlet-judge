"""Cuộc thi (theo kiểu VNOJ/DMOJ) và trang cá nhân công khai.

Cuộc thi: danh sách đang diễn ra / sắp tới / đã kết thúc, đăng ký tham gia, đề chỉ hiện khi đã bắt đầu,
nộp bài trong giờ thi gắn contest_id, bảng xếp hạng ICPC (số bài + phạt) hoặc IOI (điểm theo test, lấy lần cao nhất).
"""

import re
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func

from . import db, judge, learner, limits
from .auth import current_user, opt_user
from .submission import SubmitReq, _sub

router = APIRouter(tags=["contests"])
PENALTY_MIN = 20


def _phase(c, t=None):
    t = t or time.time()
    return "upcoming" if t < c.start_at else "running" if t < c.end_at else "ended"


def _visible_contest(s, key, u):
    c = s.query(db.Contest).filter_by(key=key).first()
    if not c or (not c.is_public and not (u and u.role == "ADMIN")):
        raise HTTPException(404, "Không tìm thấy cuộc thi")
    return c


def _brief(c, n, joined):
    return {
        "key": c.key,
        "name": c.name,
        "start_at": c.start_at,
        "end_at": c.end_at,
        "format": c.format,
        "phase": _phase(c),
        "participants": n,
        "joined": joined,
        "is_public": c.is_public,
        "rated": c.rated,
    }


@router.get("/api/contests")
def contests(u=Depends(opt_user)):
    with db.SessionLocal() as s:
        q = s.query(db.Contest)
        if not (u and u.role == "ADMIN"):
            q = q.filter(db.Contest.is_public == True)  # noqa: E712
        cs = q.order_by(db.Contest.start_at.desc()).all()
        cnt = dict(
            s.query(db.ContestParticipant.contest_id, func.count())
            .group_by(db.ContestParticipant.contest_id)
            .all()
        )
        mine = (
            {x for (x,) in s.query(db.ContestParticipant.contest_id).filter_by(user_id=u.id)} if u else set()
        )
        return [_brief(c, cnt.get(c.id, 0), c.id in mine) for c in cs]


def _problems(s, c):
    rows = (
        s.query(db.ContestProblem, db.Problem)
        .join(db.Problem, db.Problem.id == db.ContestProblem.problem_id)
        .filter(db.ContestProblem.contest_id == c.id)
        .order_by(db.ContestProblem.ordinal)
        .all()
    )
    return rows


def _label(i):
    return chr(ord("A") + i) if i < 26 else f"P{i + 1}"


@router.get("/api/contests/{key}")
def contest(key: str, u=Depends(opt_user)):
    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        n = s.query(db.ContestParticipant).filter_by(contest_id=c.id).count()
        joined = bool(u and s.query(db.ContestParticipant).filter_by(contest_id=c.id, user_id=u.id).first())
        d = _brief(c, n, joined)
        d["description"] = c.description
        d["now"] = time.time()
        show = d["phase"] != "upcoming" or (u and u.role == "ADMIN")
        probs = []
        if show:
            solved = {}
            if u:
                for pid, v in s.query(db.Submission.problem_id, db.Submission.verdict).filter_by(
                    user_id=u.id, contest_id=c.id
                ):
                    solved[pid] = "ac" if v == "AC" or solved.get(pid) == "ac" else "tried"
            for i, (cp, p) in enumerate(_problems(s, c)):
                probs.append(
                    {
                        "label": _label(i),
                        "slug": p.slug,
                        "title": p.title_vi or p.title_en,
                        "points": cp.points,
                        "rating": p.rating,
                        "status": solved.get(p.id),
                    }
                )
        d["problems"] = probs
        d["problems_hidden"] = not show
        return d


@router.post("/api/contests/{key}/join")
def join(key: str, u=Depends(current_user)):
    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        if _phase(c) == "ended":
            raise HTTPException(409, "Cuộc thi đã kết thúc")
        if not s.query(db.ContestParticipant).filter_by(contest_id=c.id, user_id=u.id).first():
            s.add(db.ContestParticipant(contest_id=c.id, user_id=u.id))
            s.commit()
        return {"ok": True}


@router.delete("/api/contests/{key}/join")
def leave(key: str, u=Depends(current_user)):
    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        if _phase(c) != "upcoming":
            raise HTTPException(409, "Chỉ huỷ đăng ký được trước khi cuộc thi bắt đầu")
        s.query(db.ContestParticipant).filter_by(contest_id=c.id, user_id=u.id).delete()
        s.commit()
        return {"ok": True}


@router.post("/api/contests/{key}/submit/{slug}")
def contest_submit(key: str, slug: str, r: SubmitReq, u=Depends(current_user)):
    limits.hit("submit", u.id)
    if r.language not in judge.LANGS:
        raise HTTPException(422, "Ngôn ngữ chưa hỗ trợ")
    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        if _phase(c) != "running":
            raise HTTPException(409, "Cuộc thi không trong giờ thi; bài nộp sẽ tính như luyện tập ở trang đề")
        if not s.query(db.ContestParticipant).filter_by(contest_id=c.id, user_id=u.id).first():
            raise HTTPException(403, "Bạn chưa đăng ký cuộc thi này")
        p = s.query(db.Problem).filter_by(slug=slug).first()
        if not p or not s.query(db.ContestProblem).filter_by(contest_id=c.id, problem_id=p.id).first():
            raise HTTPException(404, "Đề không thuộc cuộc thi")
        if p.status != "ready" or not p.n_tests:
            raise HTTPException(409, "Đề chưa có bộ test")
        x = db.Submission(
            user_id=u.id,
            problem_id=p.id,
            language=r.language,
            source=r.source,
            total=p.n_tests,
            contest_id=c.id,
        )
        s.add(x)
        s.commit()
        judge.enqueue(x.id)
        return {
            **_sub(x, slug=p.slug, title=p.title_vi),
            "learner": None,
            "learner_before": None,
            "feedback": None,
            "quality": None,
            "diagnosis": None,
        }


@router.get("/api/contests/{key}/ranking")
def ranking(key: str, u=Depends(opt_user)):
    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        probs = _problems(s, c)
        idx = {p.id: i for i, (cp, p) in enumerate(probs)}
        pts = {p.id: cp.points for cp, p in probs}
        parts = {pp.user_id: pp.joined_at for pp in s.query(db.ContestParticipant).filter_by(contest_id=c.id)}
        users = {x.id: x for x in s.query(db.User).filter(db.User.id.in_(list(parts) or ["-"]))}
        subs = (
            s.query(db.Submission)
            .filter(db.Submission.contest_id == c.id, db.Submission.created_at <= c.end_at)
            .order_by(db.Submission.created_at)
            .all()
        )
        rows = {uid: {"cells": [None] * len(probs)} for uid in parts}
        for x in subs:
            if (
                x.user_id not in rows
                or x.problem_id not in idx
                or x.status != "done"
                or x.verdict in (None, "CE", "IE")
            ):
                continue
            cell = rows[x.user_id]["cells"][idx[x.problem_id]] or {
                "tries": 0,
                "ac": False,
                "minute": None,
                "score": 0,
            }
            if c.format == "ioi":
                sc = round(pts[x.problem_id] * (x.passed / x.total if x.total else 0), 2)
                cell["tries"] += 1
                if sc > cell["score"]:
                    cell["score"], cell["minute"] = sc, int((x.created_at - c.start_at) // 60)
                cell["ac"] = cell["ac"] or x.verdict == "AC"
            elif not cell["ac"]:
                cell["tries"] += 1
                if x.verdict == "AC":
                    cell.update(ac=True, minute=int((x.created_at - c.start_at) // 60))
            rows[x.user_id]["cells"][idx[x.problem_id]] = cell
        out = []
        for uid, r in rows.items():
            cells = r["cells"]
            usr = users.get(uid)
            if c.format == "ioi":
                score = round(sum((x or {}).get("score", 0) for x in cells), 2)
                last = max([x["minute"] for x in cells if x and x["score"] > 0] or [0])
                key_ = (-score, last)
                summary = {"score": score, "last_minute": last}
            else:
                solved = sum(1 for x in cells if x and x["ac"])
                pen = sum(x["minute"] + PENALTY_MIN * (x["tries"] - 1) for x in cells if x and x["ac"])
                key_ = (-solved, pen)
                summary = {"solved": solved, "penalty": pen}
            out.append(
                {
                    "username": usr.username if usr else "?",
                    "display_name": (usr.display_name or usr.username) if usr else "?",
                    "avatar": usr.avatar if usr else None,
                    "cells": cells,
                    **summary,
                    "_k": key_,
                    "me": bool(u and u.id == uid),
                }
            )
        out.sort(key=lambda r: (r["_k"], r["username"]))
        rank, prev = 0, None
        for i, r in enumerate(out):
            if r["_k"] != prev:
                rank, prev = i + 1, r["_k"]
            r["rank"] = rank
            r.pop("_k")
        return {
            "format": c.format,
            "phase": _phase(c),
            "problems": [
                {"label": _label(i), "slug": p.slug, "points": cp.points} for i, (cp, p) in enumerate(probs)
            ],
            "rows": out,
            "penalty_minutes": PENALTY_MIN,
        }


@router.get("/api/contests/{key}/submissions")
def contest_subs(key: str, mine: bool = True, u=Depends(current_user)):
    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        q = (
            s.query(db.Submission, db.Problem)
            .join(db.Problem, db.Problem.id == db.Submission.problem_id)
            .filter(db.Submission.contest_id == c.id)
        )
        if mine or _phase(c) != "ended":
            q = q.filter(db.Submission.user_id == u.id)
        names = {x.id: x.display_name or x.username for x in s.query(db.User)}
        out = []
        for x, p in q.order_by(db.Submission.created_at.desc()).limit(500):
            d = _sub(x, slug=p.slug, title=p.title_vi or p.title_en)
            d.pop("results")
            d["user"] = names.get(x.user_id)
            out.append(d)
        return out


# ---------- quản trị cuộc thi ----------
class ContestIn(BaseModel):
    key: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=1, max_length=160)
    description: str = ""
    start_at: float
    end_at: float
    format: str = "icpc"
    is_public: bool = True
    rated: bool = False
    problems: list[dict] = []  # [{"slug": "...", "points": 100}]


def _admin(u=Depends(current_user)):
    if u.role != "ADMIN":
        raise HTTPException(403, "Chỉ quản trị viên")
    return u


def _save(s, c, r):
    if r.end_at <= r.start_at:
        raise HTTPException(422, "Giờ kết thúc phải sau giờ bắt đầu")
    if r.format not in ("icpc", "ioi"):
        raise HTTPException(422, "Thể thức là icpc hoặc ioi")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", r.key):
        raise HTTPException(422, "Mã cuộc thi chỉ gồm chữ thường, số, dấu gạch")
    c.key, c.name, c.description, c.start_at, c.end_at, c.format, c.is_public, c.rated = (
        r.key,
        r.name,
        r.description,
        r.start_at,
        r.end_at,
        r.format,
        r.is_public,
        r.rated,
    )
    s.flush()
    s.query(db.ContestProblem).filter_by(contest_id=c.id).delete()
    for i, x in enumerate(r.problems):
        p = s.query(db.Problem).filter_by(slug=str(x.get("slug", "")).strip()).first()
        if not p:
            raise HTTPException(422, f"Không có đề {x.get('slug')}")
        s.add(
            db.ContestProblem(contest_id=c.id, problem_id=p.id, ordinal=i, points=int(x.get("points") or 100))
        )


@router.post("/api/admin/contests")
def admin_create(r: ContestIn, u=Depends(_admin)):
    from .admin import audit

    with db.SessionLocal() as s:
        if s.query(db.Contest).filter_by(key=r.key).first():
            raise HTTPException(409, "Mã cuộc thi đã có")
        c = db.Contest(created_by=u.id)
        s.add(c)
        _save(s, c, r)
        s.commit()
    audit(u, "contest.create", r.key)
    return {"key": r.key}


@router.get("/api/admin/contests/{key}")
def admin_get(key: str, u=Depends(_admin)):
    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        return {
            "key": c.key,
            "name": c.name,
            "description": c.description,
            "start_at": c.start_at,
            "end_at": c.end_at,
            "format": c.format,
            "is_public": c.is_public,
            "rated": c.rated,
            "problems": [
                {"slug": p.slug, "points": cp.points, "title": p.title_vi or p.title_en}
                for cp, p in _problems(s, c)
            ],
        }


@router.put("/api/admin/contests/{key}")
def admin_update(key: str, r: ContestIn, u=Depends(_admin)):
    from .admin import audit

    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        if r.key != key and s.query(db.Contest).filter_by(key=r.key).first():
            raise HTTPException(409, "Mã cuộc thi đã có")
        _save(s, c, r)
        s.commit()
    audit(u, "contest.update", r.key)
    return {"key": r.key}


@router.delete("/api/admin/contests/{key}")
def admin_delete(key: str, u=Depends(_admin)):
    from .admin import audit

    with db.SessionLocal() as s:
        c = _visible_contest(s, key, u)
        if s.query(db.Submission).filter_by(contest_id=c.id).count():
            raise HTTPException(409, "Cuộc thi đã có bài nộp; hãy chuyển sang riêng tư thay vì xoá")
        s.query(db.ContestProblem).filter_by(contest_id=c.id).delete()
        s.query(db.ContestParticipant).filter_by(contest_id=c.id).delete()
        s.delete(c)
        s.commit()
    audit(u, "contest.delete", key)
    return {"ok": True}


# ---------- trang cá nhân ----------
@router.get("/api/users/{username}")
def profile(username: str, u=Depends(opt_user)):
    with db.SessionLocal() as s:
        x = s.query(db.User).filter_by(username=username).first()
        if not x or not x.active:
            raise HTTPException(404, "Không tìm thấy người dùng")
        rows = (
            s.query(db.Submission, db.Problem)
            .join(db.Problem, db.Problem.id == db.Submission.problem_id)
            .filter(db.Submission.user_id == x.id)
            .order_by(db.Submission.created_at.desc())
            .all()
        )
        is_me = bool(u and u.id == x.id)
        is_admin = bool(u and u.role == "ADMIN")
        pub = [(sub, p) for sub, p in rows if p.visibility == "public" or is_me or is_admin]
        solved, tried, verdicts, langs, days = {}, set(), {}, {}, {}
        for sub, p in pub:
            tried.add(p.id)
            if sub.verdict:
                verdicts[sub.verdict] = verdicts.get(sub.verdict, 0) + 1
            langs[sub.language] = langs.get(sub.language, 0) + 1
            day = time.strftime("%Y-%m-%d", time.localtime(sub.created_at))
            days[day] = days.get(day, 0) + 1
            if sub.verdict == "AC" and p.id not in solved:
                solved[p.id] = (p, sub.created_at)
        bands = [0, 0, 0, 0]
        for p, _ in solved.values():
            r = p.rating or 0
            bands[0 if r < 1200 else 1 if r < 1600 else 2 if r < 2000 else 3] += 1
        tag_count = {}
        for p, _ in solved.values():
            for t in p.tags or []:
                tag_count[t] = tag_count.get(t, 0) + 1
        lv = learner.level_summary(x.id)
        parts = (
            s.query(db.Contest)
            .join(db.ContestParticipant, db.ContestParticipant.contest_id == db.Contest.id)
            .filter(db.ContestParticipant.user_id == x.id)
            .order_by(db.Contest.start_at.desc())
            .all()
        )
        recent = []
        for sub, p in pub[:30]:
            d = _sub(sub, slug=p.slug, title=p.title_vi or p.title_en)
            d.pop("results")
            recent.append(d)
        created = s.query(db.Problem).filter_by(owner_id=x.id, visibility="public").count()
        return {
            "username": x.username,
            "display_name": x.display_name or x.username,
            "role": x.role,
            "joined_at": x.created_at,
            "avatar": x.avatar,
            "bio": x.bio or "",
            "is_me": is_me,
            "level": lv if lv and lv.get("confident") else None,
            "stats": {
                "solved": len(solved),
                "tried": len(tried),
                "submissions": len(pub),
                "ac_rate": round(verdicts.get("AC", 0) / len(pub), 2) if pub else None,
                "created": created,
            },
            "bands": bands,
            "verdicts": verdicts,
            "languages": langs,
            "days": days,
            "tags": sorted(tag_count.items(), key=lambda kv: -kv[1])[:12],
            "solved": [
                {"slug": p.slug, "title": p.title_vi or p.title_en, "rating": p.rating, "at": at}
                for p, at in sorted(solved.values(), key=lambda v: -v[1])
            ],
            "contests": [
                {"key": c.key, "name": c.name, "start_at": c.start_at, "phase": _phase(c)}
                for c in parts
                if c.is_public or is_admin
            ],
            "recent": recent,
        }
