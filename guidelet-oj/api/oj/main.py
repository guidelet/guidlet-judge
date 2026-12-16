import hashlib, hmac, json, os, queue, secrets, threading, time, logging, urllib.request
from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError
from sqlalchemy import func
from .config import STATIC_DIR, OLLAMA_URL, MODEL
from . import (
    db,
    judge,
    agent,
    build,
    home_agent,
    rag,
    limits,
    learner,
    hint,
    feedback,
    hint_routing,
    approach,
    scales,
    xai,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
app = FastAPI(
    title="Guidelet OJ", docs_url=None, redoc_url=None, openapi_url=None
)  # công khai: tắt trang tài liệu API


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.headers.get("x-forwarded-proto") == "https":
        resp.headers.setdefault("Strict-Transport-Security", "max-age=15552000")
    return resp


COOKIE = "oj_session"


@app.on_event("startup")
def _startup():
    db.init_db()
    feedback.start()
    judge.start_workers()
    from . import hint

    hint.start_log_sync()
    # đề đang dựng dở khi service khởi động lại: dựng tiếp (pipeline tự nối từ state.json)
    with db.SessionLocal() as s:
        for p in s.query(db.Problem).filter_by(status="building").all():
            build.start(p.id)


# ---------- auth ----------
def _hash(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return f"pbkdf2${salt}${hashlib.pbkdf2_hmac('sha256', pw.encode(), salt.encode(), 200_000).hex()}"


def _check(pw, h):
    _, salt, _ = h.split("$")
    return hmac.compare_digest(_hash(pw, salt), h)


def current_user(request: Request, required=True):
    tok = request.cookies.get(COOKIE)
    if tok:
        with db.SessionLocal() as s:
            se = s.get(db.Session, hashlib.sha256(tok.encode()).hexdigest())
            if se and se.expires_at > time.time():
                u = s.get(db.User, se.user_id)
                if u and u.active:
                    return u
    if required:
        raise HTTPException(401, "Bạn cần đăng nhập")
    return None


def opt_user(request: Request):
    return current_user(request, required=False)


class Cred(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=6, max_length=200)
    display_name: str = ""
    consent_training: bool = False
    invite: str = ""


def _login(resp, uid, request=None):
    tok = secrets.token_urlsafe(32)
    with db.SessionLocal() as s:
        s.add(
            db.Session(
                token_hash=hashlib.sha256(tok.encode()).hexdigest(),
                user_id=uid,
                expires_at=time.time() + 30 * 86400,
            )
        )
        s.commit()
    https = bool(request and request.headers.get("x-forwarded-proto") == "https")
    resp.set_cookie(COOKIE, tok, max_age=30 * 86400, httponly=True, samesite="lax", secure=https)


def _me(u):
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name or u.username,
        "consent_training": u.consent_training,
        "role": u.role,
        "must_change_password": u.must_change_password,
        "avatar": u.avatar,
        "bio": u.bio or "",
        "name_next_change_at": (u.name_changed_at or 0) + 7 * 86400 if u.name_changed_at else 0,
    }


@app.post("/api/auth/register")
def register(c: Cred, resp: Response, request: Request):
    limits.hit("register", limits.client_ip(request))
    code = db.get_setting("invite_code")
    if (
        db.get_setting("invite_required", "1") == "1"
        and code
        and not hmac.compare_digest(c.invite.strip(), code)
    ):
        raise HTTPException(403, "Mã mời không đúng. Hỏi người mời bạn để lấy mã.")
    with db.SessionLocal() as s:
        if s.query(db.User).filter(func.lower(db.User.username) == c.username.lower()).first():
            raise HTTPException(409, "Tên đăng nhập đã có người dùng")
        from .profile import clean_name, check_name

        dn = clean_name(c.display_name) or c.username
        if dn != c.username:
            check_name(dn, "USER")
        u = db.User(
            username=c.username,
            display_name=dn,
            password_hash=_hash(c.password),
            consent_training=c.consent_training,
        )
        s.add(u)
        s.commit()
        _login(resp, u.id, request)
        return _me(u)


@app.post("/api/auth/login")
def login(c: Cred, resp: Response, request: Request):
    limits.hit("login", limits.client_ip(request))
    limits.hit("login_user", c.username.lower())
    with db.SessionLocal() as s:
        u = s.query(db.User).filter(func.lower(db.User.username) == c.username.lower()).first()
        if not u or not _check(c.password, u.password_hash):
            raise HTTPException(401, "Sai tên đăng nhập hoặc mật khẩu")
        if not u.active:
            raise HTTPException(403, "Tài khoản đã bị khoá. Liên hệ quản trị viên.")
        _login(resp, u.id, request)
        return _me(u)


@app.post("/api/auth/logout")
def logout(request: Request, resp: Response):
    tok = request.cookies.get(COOKIE)
    if tok:
        with db.SessionLocal() as s:
            se = s.get(db.Session, hashlib.sha256(tok.encode()).hexdigest())
            if se:
                s.delete(se)
                s.commit()
    resp.delete_cookie(COOKIE)
    return {"ok": True}


class PwChange(BaseModel):
    old_password: str
    new_password: str = Field(min_length=6, max_length=200)
    consent_training: bool | None = None


@app.post("/api/me/password")
def change_password(r: PwChange, u=Depends(current_user)):
    with db.SessionLocal() as s:
        x = s.get(db.User, u.id)
        if not _check(r.old_password, x.password_hash):
            raise HTTPException(400, "Mật khẩu hiện tại không đúng")
        x.password_hash = _hash(r.new_password)
        x.must_change_password = False
        s.commit()
        return _me(x)


class Prefs(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    consent_training: bool | None = None


@app.patch("/api/me")
def update_me(r: Prefs, u=Depends(current_user)):
    with db.SessionLocal() as s:
        x = s.get(db.User, u.id)
        if r.display_name:
            raise HTTPException(422, "Đổi tên hiển thị ở trang Tài khoản (PUT /api/me/profile)")
        if r.consent_training is not None:
            x.consent_training = r.consent_training
        s.commit()
        return _me(x)


@app.get("/api/me/level")
def my_level(u=Depends(current_user)):
    """Cấp độ người học (mô hình PFA của RL-1) + bài nên làm tiếp; ghi log quyết định để học chính sách sau này."""
    return learner.assess(u.id, k=3, log_decision=True, context="problems_page")


@app.get("/api/me")
def me(u=Depends(opt_user)):
    return _me(u) if u else None


@app.get("/api/signup-info")
def signup_info():
    return {
        "invite_required": db.get_setting("invite_required", "1") == "1"
        and bool(db.get_setting("invite_code"))
    }


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------- đề ----------
def _visible(s, u):
    q = s.query(db.Problem)
    return q.filter(
        (db.Problem.visibility == "public")
        | ((db.Problem.visibility == "private") & (db.Problem.owner_id == (u.id if u else "-")))
    )


def _status_map(s, u):
    if not u:
        return {}
    rows = s.query(db.Submission.problem_id, db.Submission.verdict).filter_by(user_id=u.id).all()
    m = {}
    for pid, v in rows:
        m[pid] = "ac" if v == "AC" or m.get(pid) == "ac" else "tried"
    return m


def _brief(p, st):
    return {
        "slug": p.slug,
        "title": p.title_vi or p.title_en,
        "rating": p.rating,
        "tags": p.tags,
        "status": st.get(p.id),
        "source_kind": p.source_kind,
        "visibility": p.visibility,
        "build": p.status,
    }


@app.get("/api/problems")
def problems(u=Depends(opt_user)):
    with db.SessionLocal() as s:
        ps = _visible(s, u).order_by(db.Problem.rating.is_(None), db.Problem.rating, db.Problem.slug).all()
        st = _status_map(s, u)
        solved = dict(
            s.query(db.Submission.problem_id, func.count(func.distinct(db.Submission.user_id)))
            .filter_by(verdict="AC")
            .group_by(db.Submission.problem_id)
            .all()
        )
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
        for p in ps:
            b = _brief(p, st)
            b["solved_by"] = solved.get(p.id, 0)
            b["ac_rate"] = round(acs.get(p.id, 0) / tried[p.id], 2) if tried.get(p.id) else None
            out.append(b)
        return out


def _get_problem(s, slug, u):
    p = s.query(db.Problem).filter_by(slug=slug).first()
    if not p or (
        p.visibility != "public"
        and not (u and (u.role == "ADMIN" or (p.visibility == "private" and p.owner_id == u.id)))
        and not _in_started_contest(s, p)
    ):
        raise HTTPException(404, "Không tìm thấy đề")
    return p


def _in_running_contest(s, p, u):
    now_ = time.time()
    return (
        s.query(db.ContestProblem)
        .join(db.Contest, db.Contest.id == db.ContestProblem.contest_id)
        .join(
            db.ContestParticipant,
            (db.ContestParticipant.contest_id == db.Contest.id) & (db.ContestParticipant.user_id == u.id),
        )
        .filter(db.ContestProblem.problem_id == p.id, db.Contest.start_at <= now_, db.Contest.end_at > now_)
        .first()
        is not None
    )


def _in_started_contest(s, p):
    """Đề ẩn dùng cho cuộc thi: ai cũng xem được sau khi cuộc thi công khai chứa nó đã bắt đầu."""
    return (
        s.query(db.ContestProblem)
        .join(db.Contest, db.Contest.id == db.ContestProblem.contest_id)
        .filter(
            db.ContestProblem.problem_id == p.id,
            db.Contest.is_public == True,
            db.Contest.start_at <= time.time(),
        )
        .first()
        is not None
    )  # noqa: E712


@app.get("/api/problems/{slug}/build-progress")
def build_progress(slug: str, u=Depends(opt_user)):
    from . import progress

    with db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
        st = p.status
    return progress.progress(slug, st)


@app.get("/api/problems/{slug}")
def problem(slug: str, u=Depends(opt_user)):
    with db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
        return {
            **_brief(p, _status_map(s, u)),
            "title_en": p.title_en,
            "statement": p.statement,
            "samples": p.samples,
            "time_limit_ms": p.time_limit_ms,
            "memory_limit_mb": p.memory_limit_mb,
            "n_tests": p.n_tests,
            "source_note": p.source_note,
            "source_url": p.source_url,
            "license": p.license,
            "status_note": p.status_note,
            "has_reference": bool(p.ref_source),
            "is_owner": bool(u and p.owner_id == u.id),
        }


@app.get("/api/problems/{slug}/similar")
def similar(slug: str, u=Depends(opt_user)):
    """Đề tương tự = độ giống của đề + độ giống của lời giải tham chiếu (cùng kỹ thuật), chia theo độ khó."""
    with db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
        st = _status_map(s, u)
        solved = {q.slug for q in s.query(db.Problem) if st.get(q.id) == "ac"}
        text, ref, base, tg = rag.problem_text(p), p.ref_source, p.rating or 1200, set(p.tags)
        by_slug = {q.slug: q for q in s.query(db.Problem).filter(db.Problem.visibility == "public")}
    score = {}
    for r in rag.search("problems", text, "similar", k=40, exclude=[slug]):
        score[r["key"]] = score.get(r["key"], 0) + 0.6 * r["score"]
    if ref:
        for r in rag.search("solutions", ref, "code", k=40, exclude=[slug]):
            score[r["key"]] = score.get(r["key"], 0) + 0.4 * r["score"]
    ranked = sorted((k for k in score if k in by_slug and k not in solved), key=lambda k: -score[k])
    out = {}
    for name, lo, hi in (
        ("easier", base - 500, base - 101),
        ("same", base - 100, base + 100),
        ("harder", base + 101, base + 500),
    ):
        pick = [by_slug[k] for k in ranked if by_slug[k].rating and lo <= by_slug[k].rating <= hi][:3]
        out[name] = [
            {**_brief(q, st), "shared_tags": sorted(tg & set(q.tags)), "score": round(score[q.slug], 3)}
            for q in pick
        ]
    return out


# ---------- chạy thử, nộp ----------
class RunReq(BaseModel):
    language: str
    source: str = Field(max_length=65536)
    stdin: str | None = Field(default=None, max_length=1_000_000)


@app.post("/api/problems/{slug}/run")
def run_code(slug: str, r: RunReq, u=Depends(current_user)):
    limits.hit("run", u.id)
    if r.language not in judge.LANGS:
        raise HTTPException(422, "Ngôn ngữ chưa hỗ trợ")
    with db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
    tests = (
        [("custom", r.stdin, "")]
        if r.stdin is not None
        else [(str(k), x["input"], x["output"]) for k, x in enumerate(p.samples)]
    )
    if not tests:
        raise HTTPException(422, "Đề không có ví dụ; hãy nhập test tự tạo")
    try:
        res = judge.evaluate(r.language, r.source, tests, p.time_limit_ms, p.memory_limit_mb, p.checker)
    except Exception as e:
        raise HTTPException(503, f"Máy chấm đang bận hoặc lỗi: {e}")
    if res.get("compileError"):
        return {"compile_error": res["compileError"][:4000], "results": []}
    out = []
    for x in res["results"]:
        v = x["verdict"]
        if r.stdin is not None and v in ("AC", "WA"):
            v = "OK"
        out.append(
            {
                "id": x["id"],
                "verdict": v,
                "stdout": (x.get("stdout") or "")[:20000],
                "stderr": (x.get("stderr") or "")[:4000],
                "ms": x.get("elapsedMs"),
                "kb": x.get("memoryKb"),
            }
        )
    return {"results": out}


class SubmitReq(BaseModel):
    language: str
    source: str = Field(min_length=1, max_length=65536)

    @field_validator("source", mode="before")
    @classmethod
    def require_source(cls, value):
        if isinstance(value, str) and not value.strip():
            raise PydanticCustomError(
                "empty_source", "Chưa có mã để nộp. Hãy viết mã vào trình soạn thảo trước."
            )
        return value


def _sub(x, with_source=False, title=None, slug=None):
    d = {
        "id": x.id,
        "problem_slug": slug,
        "problem_title": title,
        "language": x.language,
        "status": x.status,
        "verdict": x.verdict,
        "passed": x.passed,
        "total": x.total,
        "max_ms": x.max_ms,
        "max_kb": x.max_kb,
        "created_at": x.created_at,
        "results": x.results,
        "compile_error": x.compile_error,
        "error": x.error,
    }
    if with_source:
        d["source"] = x.source
    return d


@app.post("/api/problems/{slug}/submit")
def submit(slug: str, r: SubmitReq, u=Depends(current_user)):
    limits.hit("submit", u.id)
    if r.language not in judge.LANGS:
        raise HTTPException(422, "Ngôn ngữ chưa hỗ trợ")
    with db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
        if p.status != "ready" or not p.n_tests:
            raise HTTPException(409, "Đề chưa có bộ test")
        x = db.Submission(
            user_id=u.id, problem_id=p.id, language=r.language, source=r.source, total=p.n_tests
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


@app.get("/api/submissions")
def submissions(problem: str | None = None, mine: bool = True, u=Depends(current_user)):
    with db.SessionLocal() as s:
        q = s.query(db.Submission, db.Problem).join(db.Problem, db.Problem.id == db.Submission.problem_id)
        if mine:
            q = q.filter(db.Submission.user_id == u.id)
        else:
            q = q.filter(db.Problem.visibility == "public")
        if problem:
            q = q.filter(db.Problem.slug == problem)
        rows = q.order_by(db.Submission.created_at.desc()).limit(100).all()
        users = {x.id: x.display_name or x.username for x in s.query(db.User).all()}
        out = []
        for x, p in rows:
            d = _sub(x, slug=p.slug, title=p.title_vi or p.title_en)
            d.pop("results")
            d["user"] = users.get(x.user_id)
            out.append(d)
        return out


@app.get("/api/submissions/{sid}")
def submission(sid: str, u=Depends(current_user)):
    with db.SessionLocal() as s:
        x = s.get(db.Submission, sid)
        if not x or x.user_id != u.id:
            raise HTTPException(404, "Không tìm thấy bài nộp")
        p = s.get(db.Problem, x.problem_id)
        out = {
            **_sub(x, True, p.title_vi or p.title_en, p.slug),
            "learner": None,
            "learner_before": None,
            "feedback": x.feedback,
            "quality": x.quality,
            "diagnosis": scales.public_diagnosis(x.diagnosis),
            "knowledge": (x.feedback or {}).get("report", {}).get("knowledge"),
        }
    if x.status == "done":
        if x.feedback and x.feedback.get("hint") and xai.enabled():
            out["xai_enabled"] = True
        try:
            out["learner"], out["learner_before"] = learner.level_summary(
                x.user_id, submitted_at=x.created_at
            )
        except Exception:
            logging.exception("learner summary %s", sid)
    return out


# ---------- bố cục ----------
@app.get("/api/layout/{page}")
def get_layout(page: str, u=Depends(current_user)):
    with db.SessionLocal() as s:
        l = s.get(db.Layout, (u.id, page))
        return l.layout if l else None


@app.put("/api/layout/{page}")
def put_layout(page: str, body: dict, u=Depends(current_user)):
    with db.SessionLocal() as s:
        l = s.get(db.Layout, (u.id, page))
        if l:
            l.layout = body
        else:
            s.add(db.Layout(user_id=u.id, page=page, layout=body))
        s.commit()
        return {"ok": True}


# ---------- trợ lý ----------
class ChatReq(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    code: str = Field(default="", max_length=65536)
    language: str = "cpp17"
    mode: str = Field(default="hoc", pattern="^(hoc|luyen|tac_gia)$")
    hint_level: int = Field(default=0, ge=0, le=4)
    hint_request: bool = False  # bấm nút Gợi ý 1/2/3: dùng model sinh hint đang chọn trong Quản trị


def _thread(s, u, p):
    with db.thread_lock:
        t = s.query(db.Thread).filter_by(user_id=u.id, problem_id=p.id, kind="solve").first()
        if not t:
            t = db.Thread(user_id=u.id, problem_id=p.id, kind="solve", messages=[])
            s.add(t)
            s.commit()
        return t


def _thread_messages(s, thread):
    ids = {entry["submission_report"] for entry in thread.messages if entry.get("submission_report")}
    reports = {}
    if ids:
        for sub in s.query(db.Submission).filter(
            db.Submission.id.in_(ids),
            db.Submission.user_id == thread.user_id,
            db.Submission.created_at > (thread.cleared_at or 0),
        ):
            report = (sub.feedback or {}).get("report")
            if report:
                reports[sub.id] = {
                    "at": sub.created_at,
                    "report": {
                        **report,
                        "hint": sub.feedback.get("hint"),
                        "quality": sub.quality,
                        **(
                            {"explanation_id": sub.feedback["explanation_id"]}
                            if sub.feedback.get("explanation_id")
                            else {}
                        ),
                    },
                }
    messages = [
        {**entry, **reports[entry["submission_report"]]} if entry.get("submission_report") else entry
        for entry in thread.messages
        if not entry.get("submission_report") or entry["submission_report"] in reports
    ]
    return sorted(messages, key=lambda entry: entry.get("at") or 0)


@app.get("/api/hints/{hint_id}/explanation")
def hint_explanation(hint_id: str, u=Depends(current_user)):
    return xai.explain(hint_id, u)


@app.get("/api/hint-status")
def hint_status(u=Depends(current_user)):
    return {"m3_loading": hint.loading()}


@app.get("/api/problems/{slug}/assistant")
def get_thread(slug: str, u=Depends(current_user)):
    with db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
        t = _thread(s, u, p)
        messages = _thread_messages(s, t)
    return {
        "messages": messages,
        "hint_level": t.hint_level,
        "cleared_at": t.cleared_at,
        "m3_loading": p.owner_id != u.id and hint.loading(),
        **({"xai_enabled": True} if xai.enabled() else {}),
    }


@app.delete("/api/problems/{slug}/assistant")
def clear_thread(slug: str, u=Depends(current_user)):
    with db.thread_lock, db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
        t = _thread(s, u, p)
        t.messages = []
        t.hint_level = 0
        t.last_hint = None
        t.cleared_at = cleared_at = time.time()
        s.commit()
        return {"ok": True, "cleared_at": cleared_at}


@app.post("/api/problems/{slug}/assistant")
def chat(slug: str, r: ChatReq, u=Depends(current_user)):
    limits.hit("chat", u.id)
    with db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
        if u.role != "ADMIN" and _in_running_contest(s, p, u):
            raise HTTPException(
                403, "Trợ lý AI tạm tắt với đề này vì bạn đang tham gia một cuộc thi chứa nó."
            )
        t = _thread(s, u, p)
        mode = "tac_gia" if p.owner_id == u.id else r.mode
        level = max(t.hint_level, r.hint_level)
        if r.hint_level > t.hint_level:
            from . import policy_log

            threading.Thread(
                target=policy_log.student_requested, args=(u.id, p.id, r.hint_level, mode), daemon=True
            ).start()
    q: "queue.Queue" = queue.Queue()
    emit = lambda ev, data: q.put((ev, data))

    def work():
        events = []

        def em(ev, data):
            events.append({"event": ev, **data})
            emit(ev, data)

        try:
            source, saved, final_level = None, None, level

            def fallback():
                return agent.run(u, p, t, r.message, r.code, r.language, mode, level, em)

            route = hint_routing.classify(r.message)
            text_routing = mode == "hoc" and not r.hint_request and hint_routing.enabled()
            approach_on = mode == "hoc" and r.hint_level < 4 and approach.enabled()
            howto = approach_on and text_routing and level < 4 and hint_routing.is_howto(r.message, route)
            needs_starter_check = r.hint_request or howto or (text_routing and route == "hint")
            starter = approach_on and needs_starter_check and approach.starter_code(r.code, r.language)
            grounded_howto = howto and not starter
            if approach_on and text_routing and route == "solution" and t.hint_level < 4:
                ans = hint_routing.LOCKED
            elif starter and (
                (r.hint_request and 1 <= r.hint_level <= 3)
                or (text_routing and (t.hint_level < 3 if howto else route == "hint"))
            ):
                ans, meta, final_level = approach.respond(u, p, t, r, level, em)
                source = hint.source(meta)
            elif r.hint_request and 1 <= r.hint_level <= 3 and level < 4 and mode != "tac_gia":
                ans, meta = hint.answer(u, p, r.code, r.language, r.hint_level, mode, em, fallback)
                source = hint.source(meta)
                saved = hint_routing.basis(ans, meta, r.code, r.hint_level)
                if ans and source["served_by"].startswith("m2:"):
                    ans = f"**Gợi ý {r.hint_level}** · {ans}"
            elif (
                text_routing
                and r.hint_level < 4
                and (route != "solution" or t.hint_level < 4)
                and (grounded_howto or hint.current() != "gemma4-cloud")
            ):
                ans, meta, saved, final_level = hint_routing.respond(
                    u, p, t, r, em, level, route="hint" if grounded_howto else route
                )
                source = hint.source(meta)
            else:
                ans = fallback()
            if ans is not None:
                with db.thread_lock, db.SessionLocal() as s2:
                    tt = s2.get(db.Thread, t.id)
                    if tt.cleared_at != t.cleared_at:
                        return
                    tt.messages = tt.messages + [
                        {"role": "user", "content": r.message, "at": time.time()},
                        {
                            "role": "assistant",
                            "content": ans,
                            "hint_source": source,
                            "tools": [
                                e for e in events if e["event"] == "tool" and e.get("status") == "finished"
                            ],
                            "at": time.time(),
                        },
                    ]
                    if saved:
                        tt.last_hint = saved
                    tt.hint_level = max(tt.hint_level, final_level)
                    tt.updated_at = time.time()
                    s2.commit()
                emit("message", {"content": ans, "hint_level": final_level})
        except Exception as e:
            logging.exception("chat")
            emit("error", {"message": str(e)[:300]})
        finally:
            emit("done", {})

    threading.Thread(target=work, daemon=True).start()

    def stream():
        while True:
            try:
                ev, data = q.get(timeout=15)
            except queue.Empty:
                yield ": ping\n\n"
                continue
            yield f"event: {ev}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            if ev == "done":
                break

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------- chat trang chủ ----------
def _sse(q):
    while True:
        try:
            ev, data = q.get(timeout=15)
        except queue.Empty:
            yield ": ping\n\n"
            continue
        yield f"event: {ev}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        if ev == "done":
            break


@app.get("/api/chats")
def chats(u=Depends(current_user)):
    with db.SessionLocal() as s:
        return [
            {
                "id": t.id,
                "title": t.title or "Hội thoại",
                "updated_at": t.updated_at,
                "messages": len(t.messages),
            }
            for t in s.query(db.Thread)
            .filter_by(user_id=u.id, kind="home")
            .order_by(db.Thread.updated_at.desc())
            .limit(100)
        ]


@app.get("/api/chats/{tid}")
def chat_get(tid: str, u=Depends(current_user)):
    with db.SessionLocal() as s:
        t = s.get(db.Thread, tid)
        if not t or t.user_id != u.id or t.kind != "home":
            raise HTTPException(404, "Không có hội thoại này")
        return {
            "id": t.id,
            "title": t.title,
            "messages": t.messages,
            "draft": t.draft,
            "duplicate": find_duplicate(t.draft) if t.draft else None,
        }


@app.delete("/api/chats/{tid}")
def chat_delete(tid: str, u=Depends(current_user)):
    with db.SessionLocal() as s:
        t = s.get(db.Thread, tid)
        if not t or t.user_id != u.id or t.kind != "home":
            raise HTTPException(404, "Không có hội thoại này")
        s.delete(t)
        s.commit()
        return {"ok": True}


class HomeMsg(BaseModel):
    message: str = Field(min_length=1, max_length=20000)


@app.post("/api/chats/{tid}/messages")
def chat_send(tid: str, r: HomeMsg, u=Depends(current_user)):
    limits.hit("chat", u.id)
    with db.SessionLocal() as s:
        if tid == "new":
            t = db.Thread(user_id=u.id, kind="home", title=home_agent.title_for(r.message), messages=[])
            s.add(t)
            s.commit()
        else:
            t = s.get(db.Thread, tid)
            if not t or t.user_id != u.id or t.kind != "home":
                raise HTTPException(404, "Không có hội thoại này")
    q: "queue.Queue" = queue.Queue()
    emit = lambda ev, data: q.put((ev, data))
    emit("thread", {"id": t.id, "title": t.title})

    def work():
        tools = []

        def em(ev, data):
            if ev == "tool" and data.get("status") == "finished":
                tools.append({"name": data["name"], "summary": data.get("summary")})
            emit(ev, data)

        try:
            ans, draft = home_agent.run(u, t, r.message, em)
            if ans is not None:
                with db.SessionLocal() as s2:
                    tt = s2.get(db.Thread, t.id)
                    if draft:
                        tt.draft = draft
                    tt.messages = tt.messages + [
                        {"role": "user", "content": r.message, "at": time.time()},
                        {"role": "assistant", "content": ans, "tools": tools, "at": time.time()},
                    ]
                    tt.updated_at = time.time()
                    s2.commit()
                emit("message", {"content": ans})
                if draft:
                    emit("draft", {"draft": draft, "duplicate": find_duplicate(draft)})
        except Exception as e:
            logging.exception("home chat")
            emit("error", {"message": str(e)[:300]})
        finally:
            emit("done", {})

    threading.Thread(target=work, daemon=True).start()
    return StreamingResponse(
        _sse(q),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


class ChatCreate(BaseModel):
    source_note: str = Field(default="", max_length=300)


@app.post("/api/chats/{tid}/create")
def chat_create(tid: str, r: ChatCreate, u=Depends(current_user)):
    limits.hit("create", u.id)
    with db.SessionLocal() as s:
        t = s.get(db.Thread, tid)
        if not t or t.user_id != u.id or t.kind != "home":
            raise HTTPException(404, "Không có hội thoại này")
        if not t.draft:
            raise HTTPException(409, "Chưa có đề nháp trong hội thoại này")
        d = t.draft
    slug = make_problem(u, d, d.get("kind"), r.source_note)
    with db.SessionLocal() as s:
        t = s.get(db.Thread, tid)
        t.messages = t.messages + [
            {
                "role": "assistant",
                "content": f"Đã tạo đề **{d.get('title')}** ([{slug}](/bai/{slug})). Hệ thống đang sinh bộ test và lời giải tham chiếu, khoảng 3–8 phút.",
                "at": time.time(),
            }
        ]
        t.draft = None
        t.updated_at = time.time()
        s.commit()
    return {"slug": slug}


# ---------- lộ trình ----------
LEVELS = [
    ("L1 · Nền tảng", ["implementation", "brute force", "sortings", "strings"]),
    ("L2 · Tư duy cơ bản", ["greedy", "math", "constructive algorithms", "number theory"]),
    ("L3 · Kỹ thuật dãy", ["two pointers", "binary search", "prefix sums", "bitmasks"]),
    ("L4 · Quy hoạch động và tổ hợp", ["dp", "combinatorics", "probabilities"]),
    (
        "L5 · Đồ thị và cấu trúc dữ liệu",
        ["graphs", "dfs and similar", "trees", "shortest paths", "dsu", "data structures"],
    ),
]
TAG_VI = {
    "implementation": "Cài đặt",
    "brute force": "Duyệt",
    "sortings": "Sắp xếp",
    "strings": "Xâu",
    "greedy": "Tham lam",
    "math": "Toán",
    "constructive algorithms": "Xây dựng",
    "number theory": "Số học",
    "two pointers": "Hai con trỏ",
    "binary search": "Chặt nhị phân",
    "prefix sums": "Tổng tiền tố",
    "bitmasks": "Bitmask",
    "dp": "Quy hoạch động",
    "combinatorics": "Tổ hợp",
    "probabilities": "Xác suất",
    "graphs": "Đồ thị",
    "dfs and similar": "DFS/BFS",
    "trees": "Cây",
    "shortest paths": "Đường đi ngắn nhất",
    "dsu": "DSU",
    "data structures": "Cấu trúc dữ liệu",
    "games": "Trò chơi",
    "geometry": "Hình học",
    "hashing": "Hash",
    "interactive": "Tương tác",
    "matrices": "Ma trận",
    "divide and conquer": "Chia để trị",
    "sortings ": "Sắp xếp",
    "*special": "Đặc biệt",
    "ternary search": "Chặt tam phân",
    "graph matchings": "Cặp ghép",
    "flows": "Luồng",
    "string suffix structures": "Cấu trúc hậu tố",
    "fft": "FFT",
    "2-sat": "2-SAT",
    "meet-in-the-middle": "Meet in the middle",
    "schedules": "Lập lịch",
    "expression parsing": "Phân tích biểu thức",
    "chinese remainder theorem": "Định lý thặng dư Trung Hoa",
}


@app.get("/api/tags")
def tags():
    return TAG_VI


@app.get("/api/roadmap")
def roadmap(u=Depends(opt_user)):
    with db.SessionLocal() as s:
        ps = s.query(db.Problem).filter_by(visibility="public").all()
        st = _status_map(s, u)
        out = []
        for name, tl in LEVELS:
            concepts = []
            for t in tl:
                items = sorted((p for p in ps if t in p.tags), key=lambda p: p.rating or 0)
                if not items:
                    continue
                done = sum(st.get(p.id) == "ac" for p in items)
                concepts.append(
                    {
                        "tag": t,
                        "name": TAG_VI.get(t, t),
                        "total": len(items),
                        "done": done,
                        "mastery": round(min(1, done / max(1, min(len(items), 8))), 2),
                        "problems": [_brief(p, st) for p in items[:12]],
                    }
                )
            out.append({"level": name, "concepts": concepts})
        return out


# ---------- tạo đề ----------
class CreateChat(BaseModel):
    kind: str | None = None  # bỏ trống: model tự nhận biết
    messages: list[dict]
    draft: dict | None = None


DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
        "draft": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "legend": {"type": "string"},
                "input": {"type": "string"},
                "output": {"type": "string"},
                "note": {"type": "string"},
                "time_limit_ms": {"type": "integer"},
                "memory_limit_mb": {"type": "integer"},
                "samples": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"input": {"type": "string"}, "output": {"type": "string"}},
                    },
                },
                "tags": {"type": "array", "items": {"type": "string"}},
                "estimated_rating": {"type": "integer"},
                "missing": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    "required": ["reply", "draft"],
}
CREATE_SYS = (
    "Bạn giúp người dùng tạo một đề lập trình thi đấu chuẩn bằng tiếng Việt. Tin nhắn đầu của người dùng có thể là (a) ý tưởng mô tả bằng lời, "
    'hoặc (b) một đề dán từ nơi khác (thường đủ các phần đề, input, output, ví dụ; có thể bằng tiếng Anh). Tự nhận biết và ghi vào draft.kind là "idea" hoặc "paste".\n'
    "- Với ý tưởng: hỏi lại tối đa 3 điều còn mơ hồ (giới hạn n, có nhiều đáp án không, định dạng ra) trước khi chốt; viết legend, input, output (có giới hạn), "
    "1–2 ví dụ ĐÚNG (tự kiểm tra kỹ output), ghi chú.\n"
    "- Với đề dán vào: tách thành các trường, dịch sang tiếng Việt nếu cần, giữ nguyên công thức và ví dụ; KHÔNG tự bịa giới hạn còn thiếu, hãy ghi vào missing và hỏi lại.\n"
    "Công thức dùng $...$."
)


def parse_json(txt):
    """Model cloud có thể bỏ qua `format` và bọc JSON trong ```json; lấy đối tượng ngoài cùng và sửa escape LaTeX."""
    import re

    m = re.search(r"\{.*\}", txt, re.S)
    if not m:
        raise ValueError("model không trả JSON")
    raw = m.group(0)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return json.loads(re.sub(r'\\(?!["\\/u]|n(?![a-z]))', r"\\\\", raw))


def find_duplicate(d):
    """Gợi ý đề gần trùng bằng embedding (Qwen3-Embedding, service guidelet-rag)."""
    text = f"{d.get('title', '')}\n\n{d.get('legend', '')}\n\nInput\n{d.get('input', '')}\n\nOutput\n{d.get('output', '')}"
    return rag.duplicate(text)


def make_problem(u, d, kind=None, source_note=""):
    if not d.get("title") or not d.get("legend") or not d.get("samples"):
        raise HTTPException(422, "Đề cần có tiêu đề, nội dung và ít nhất một ví dụ")
    with db.SessionLocal() as s:
        n = s.query(db.Problem).filter_by(owner_id=u.id).count() + 1
        p = db.Problem(
            slug=f"U{u.username[:12].upper()}{n:02d}{secrets.token_hex(2).upper()}",
            title_vi=d["title"][:200],
            statement={"vi": {k: d.get(k, "") or "" for k in ("legend", "input", "output", "note")}},
            samples=[
                {"input": x.get("input", ""), "output": x.get("output", "")} for x in d.get("samples", [])
            ][:5],
            tags=(d.get("tags") or [])[:6],
            rating=d.get("estimated_rating"),
            time_limit_ms=int(d.get("time_limit_ms") or 1000),
            memory_limit_mb=int(d.get("memory_limit_mb") or 256),
            visibility="private",
            owner_id=u.id,
            source_kind="user_pasted" if (kind or d.get("kind")) == "paste" else "user_created",
            source_note=("Nguồn: người dùng cung cấp" + (f" · {source_note}" if source_note else "")),
            status="draft",
            status_note="Đang chuẩn bị dựng bộ test",
        )
        s.add(p)
        s.commit()
        pid, slug = p.id, p.slug
    build.start(pid)
    rag.index_problem_async(pid)
    return slug


@app.post("/api/create/chat")
def create_chat(r: CreateChat, u=Depends(current_user)):
    msgs = [
        {
            "role": "system",
            "content": CREATE_SYS
            + '\nLuôn trả về DUY NHẤT một đối tượng JSON: {"reply": lời nhắn ngắn cho người dùng, "draft": {kind, title, legend, input, output, note, time_limit_ms, memory_limit_mb, samples: [{input, output}], tags (thẻ Codeforces tiếng Anh), estimated_rating, missing: []}}.',
        }
    ]
    if r.draft:
        msgs.append(
            {"role": "system", "content": "Đề nháp hiện tại: " + json.dumps(r.draft, ensure_ascii=False)}
        )
    msgs += [
        {"role": m["role"], "content": str(m["content"])[:20000]}
        for m in r.messages[-12:]
        if m.get("role") in ("user", "assistant")
    ]
    body = {
        "model": MODEL,
        "messages": msgs,
        "stream": False,
        "format": DRAFT_SCHEMA,
        "options": {"temperature": 0.3},
    }
    req = urllib.request.Request(
        OLLAMA_URL + "/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            j = parse_json(json.load(resp)["message"]["content"])
    except Exception as e:
        raise HTTPException(503, f"Model chưa trả lời được: {e}")
    j["duplicate"] = find_duplicate(j.get("draft") or {})
    return j


class CreateSave(BaseModel):
    kind: str | None = None
    draft: dict
    source_note: str = ""


@app.post("/api/create/save")
def create_save(r: CreateSave, u=Depends(current_user)):
    return {"slug": make_problem(u, r.draft, r.kind, r.source_note)}


@app.post("/api/my-problems/{slug}/rebuild")
def rebuild(slug: str, u=Depends(current_user)):
    with db.SessionLocal() as s:
        p = _get_problem(s, slug, u)
        if p.owner_id != u.id:
            raise HTTPException(403, "Chỉ tác giả được dựng lại đề")
        if p.status == "building":
            raise HTTPException(409, "Đề đang được dựng")
        pid = p.id
    build.start(pid)
    return {"ok": True}


@app.get("/api/my-problems")
def my_problems(u=Depends(current_user)):
    with db.SessionLocal() as s:
        return [
            {**_brief(p, {}), "status_note": p.status_note, "n_tests": p.n_tests}
            for p in s.query(db.Problem).filter_by(owner_id=u.id).order_by(db.Problem.created_at.desc())
        ]


from .admin import router as _admin_router  # noqa: E402  (đặt trước route SPA)

app.include_router(_admin_router)
from .contests import router as _contest_router  # noqa: E402

app.include_router(_contest_router)
from .profile import router as _profile_router  # noqa: E402

app.include_router(_profile_router)


# ---------- giao diện tĩnh (SPA) ----------
if STATIC_DIR.exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404)
        f = STATIC_DIR / path
        return FileResponse(f if path and f.is_file() else STATIC_DIR / "index.html")
