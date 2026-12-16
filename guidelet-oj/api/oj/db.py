import secrets
import threading
import time

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import DB_URL

engine = create_engine(
    DB_URL, connect_args={"check_same_thread": False, "timeout": 30} if DB_URL.startswith("sqlite") else {}
)
if DB_URL.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _pragma(conn, _):
        c = conn.cursor()
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.close()


SessionLocal = sessionmaker(engine, expire_on_commit=False)
thread_lock = threading.RLock()
now = time.time
nid = lambda p: f"{p}_{secrets.token_hex(6)}"


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: nid("usr"))
    username: Mapped[str] = mapped_column(String(40), unique=True)
    display_name: Mapped[str] = mapped_column(String(80), default="")
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(8), default="USER")  # USER | ADMIN
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_training: Mapped[bool] = mapped_column(Boolean, default=False)
    anon_id: Mapped[str] = mapped_column(String(32), default=lambda: "u_" + secrets.token_hex(8))
    avatar: Mapped[str | None] = mapped_column(String(80), nullable=True)
    bio: Mapped[str] = mapped_column(Text, default="")
    name_changed_at: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[float] = mapped_column(Float, default=now)


class Session(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[float] = mapped_column(Float)


class Problem(Base):
    __tablename__ = "problems"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: nid("prb"))
    slug: Mapped[str] = mapped_column(String(40), unique=True)
    title_vi: Mapped[str] = mapped_column(Text, default="")
    title_en: Mapped[str] = mapped_column(Text, default="")
    statement: Mapped[dict] = mapped_column(
        JSON, default=dict
    )  # {"vi": {legend,input,output,note}, "en": {...}}
    samples: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    time_limit_ms: Mapped[int] = mapped_column(Integer, default=1000)
    memory_limit_mb: Mapped[int] = mapped_column(Integer, default=256)
    checker: Mapped[str] = mapped_column(String(24), default="TOKEN")
    visibility: Mapped[str] = mapped_column(String(10), default="public")  # public | private
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    source_kind: Mapped[str] = mapped_column(String(16), default="bank")  # bank | user_created | user_pasted
    source_note: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    license: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(12), default="ready")  # draft | building | ready
    status_note: Mapped[str] = mapped_column(Text, default="")
    ref_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    approach_profile: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    ref_source: Mapped[str | None] = mapped_column(Text, nullable=True)  # không bao giờ trả cho client
    n_tests: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[float] = mapped_column(Float, default=now)


class Testcase(Base):
    __tablename__ = "testcases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    problem_id: Mapped[str] = mapped_column(ForeignKey("problems.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    input_text: Mapped[str] = mapped_column(Text)
    expected_output: Mapped[str] = mapped_column(Text)


class Submission(Base):
    __tablename__ = "submissions"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: nid("sub"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    problem_id: Mapped[str] = mapped_column(ForeignKey("problems.id"), index=True)
    language: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | judging | done | error
    verdict: Mapped[str | None] = mapped_column(String(8), nullable=True)
    passed: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    max_ms: Mapped[int] = mapped_column(Integer, default=0)
    max_kb: Mapped[int] = mapped_column(Integer, default=0)
    results: Mapped[list] = mapped_column(JSON, default=list)
    compile_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=now, index=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    diagnosis: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    quality: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    feedback: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    contest_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)


class Layout(Base):
    __tablename__ = "layouts"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    page: Mapped[str] = mapped_column(String(24), primary_key=True)
    layout: Mapped[dict] = mapped_column(JSON, default=dict)


class Thread(Base):
    __tablename__ = "threads"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: nid("thd"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    problem_id: Mapped[str | None] = mapped_column(ForeignKey("problems.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(12), default="solve")  # solve | home
    title: Mapped[str] = mapped_column(String(120), default="")
    draft: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # đề nháp đang soạn trong chat
    messages: Mapped[list] = mapped_column(JSON, default=list)  # [{role, content, events?}]
    last_hint: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    hint_level: Mapped[int] = mapped_column(Integer, default=0)
    cleared_at: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    updated_at: Mapped[float] = mapped_column(Float, default=now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


def get_setting(key, default=""):
    with SessionLocal() as s:
        x = s.get(Setting, key)
        return x.value if x else default


def set_setting(key, value):
    with SessionLocal() as s:
        x = s.get(Setting, key)
        if x:
            x.value = value
        else:
            s.add(Setting(key=key, value=value))
        s.commit()


class Contest(Base):
    __tablename__ = "contests"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: nid("cst"))
    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    start_at: Mapped[float] = mapped_column(Float)
    end_at: Mapped[float] = mapped_column(Float)
    format: Mapped[str] = mapped_column(String(8), default="icpc")  # icpc | ioi
    is_public: Mapped[bool] = mapped_column(Boolean, default=True)
    rated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[float] = mapped_column(Float, default=now)


class ContestProblem(Base):
    __tablename__ = "contest_problems"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contest_id: Mapped[str] = mapped_column(ForeignKey("contests.id", ondelete="CASCADE"), index=True)
    problem_id: Mapped[str] = mapped_column(ForeignKey("problems.id"))
    ordinal: Mapped[int] = mapped_column(Integer, default=0)
    points: Mapped[int] = mapped_column(Integer, default=100)


class ContestParticipant(Base):
    __tablename__ = "contest_participants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    contest_id: Mapped[str] = mapped_column(ForeignKey("contests.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    joined_at: Mapped[float] = mapped_column(Float, default=now)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[float] = mapped_column(Float, default=now, index=True)
    actor_id: Mapped[str] = mapped_column(String(32), index=True)
    actor: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(80), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


# cột thêm sau lần tạo bảng đầu tiên (SQLite không tự thêm cột)
_ADDED = {
    "users": [
        ("active", "BOOLEAN NOT NULL DEFAULT 1"),
        ("must_change_password", "BOOLEAN NOT NULL DEFAULT 0"),
        ("avatar", "VARCHAR(80)"),
        ("bio", "TEXT NOT NULL DEFAULT ''"),
        ("name_changed_at", "FLOAT NOT NULL DEFAULT 0"),
    ],
    "problems": [("approach_profile", "JSON")],
    "submissions": [
        ("feedback", "JSON"),
        ("quality", "JSON"),
        ("diagnosis", "JSON"),
        ("contest_id", "VARCHAR(32)"),
    ],
    "threads": [
        ("title", "VARCHAR(120) NOT NULL DEFAULT ''"),
        ("draft", "JSON"),
        ("last_hint", "JSON"),
        ("cleared_at", "FLOAT NOT NULL DEFAULT 0"),
    ],
}


def init_db():
    Base.metadata.create_all(engine)
    from sqlalchemy import text

    with engine.begin() as c:
        for table, cols in _ADDED.items():
            have = {r[1] for r in c.execute(text(f"PRAGMA table_info({table})"))}
            for name, ddl in cols:
                if name not in have:
                    c.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
