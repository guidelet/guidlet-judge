"""Tools cho harness assistant (F6) — 9 tool read-only, scoped theo quyền user.

Server giữ scope qua ContextVar: việc lọc theo user/role không bao giờ đến từ
model. Input ẩn không bao giờ trả về qua tool (kể cả admin). Lỗi trả về chuỗi
thân thiện để model tự sửa.
"""

from __future__ import annotations

import contextvars

import sqlalchemy as sa
from langchain_core.tools import BaseTool, tool
from sqlalchemy.exc import SQLAlchemyError

from ktoxz.adapters.database import Database
from ktoxz.domain.scope import RunScope
from ktoxz.domain.text_budget import join_budgeted
from ktoxz.errors import TestgenUnavailable
from ktoxz.logging_setup import get_logger
from ktoxz.ports import TestgenGateway

log = get_logger(__name__)

MAX_TOOL_OUTPUT_CHARS = 6000
IN_FLIGHT = ("QUEUED", "COMPILING", "RUNNING")


# ContextVar (không phải biến toàn cục): giá trị riêng cho từng task asyncio, harness đặt
# trước mỗi lượt. Tool do model gọi nên không nhận scope qua tham số được; lọc quyền
# luôn lấy từ đây, không bao giờ từ đối số model đưa vào.
current_scope: contextvars.ContextVar[RunScope | None] = contextvars.ContextVar(
    "ktoxz_run_scope", default=None
)


def _get_scope() -> RunScope:
    s = current_scope.get()
    if s is None:
        raise RuntimeError("tool called outside of a ktoxz run scope")
    return s


def _tool_error(tool: str, e: Exception) -> str:
    log.warning("agent_tool_error", tool=tool, error=str(e)[:300])
    return f"Lỗi công cụ ({tool}): {str(e)[:200]}. Hãy kiểm tra lại id rồi thử lại."


def build_tools(database: Database, testgen: TestgenGateway, max_output_chars: int) -> list[BaseTool]:
    """Dựng 9 tool read-only, gắn sẵn DB và client TestcaseGenerator.

    Args:
        database: Kết nối DB của tiến trình.
        testgen: Gateway đọc dữ liệu sinh testcase.
        max_output_chars: Ngưỡng ký tự khi ghép nhiều kết quả.

    Returns:
        Danh sách tool LangChain để đăng ký vào agent.
    """
    session_scope = database.session_scope

    def _join_budgeted(parts: list[str]) -> str:
        return join_budgeted(parts, max_output_chars)

    @tool
    async def list_problems(limit: int = 30) -> str:
        """Liệt kê các bài toán trên KtoxzJudge (id, tiêu đề, giới hạn, điểm).

        Args:
            limit: Số bài tối đa (1-50).
        """
        _get_scope()
        try:
            async with session_scope() as db:
                rows = (
                    await db.execute(
                        sa.text(
                            "SELECT p.id, p.title, p.time_limit_ms, p.memory_limit_mb, "
                            "COUNT(t.id) AS test_count, COALESCE(SUM(t.points), 0) AS points "
                            "FROM problems p LEFT JOIN testcases t ON t.problem_id = p.id "
                            "WHERE p.deleted_at IS NULL "
                            "GROUP BY p.id ORDER BY p.created_at DESC LIMIT :lim"
                        ),
                        {"lim": max(1, min(int(limit or 30), 50))},
                    )
                ).fetchall()
        except (SQLAlchemyError, ValueError, TypeError) as e:
            return _tool_error("list_problems", e)
        if not rows:
            return "Chưa có bài toán nào trên hệ thống."
        lines = [
            f"- id={r[0]} | {r[1]} | {r[2]}ms / {r[3]}MB | {int(r[4])} test | {int(r[5])} điểm" for r in rows
        ]
        out = "\n".join(lines)
        return out[:MAX_TOOL_OUTPUT_CHARS]

    @tool
    async def get_problem(problem_id: str) -> str:
        """Xem chi tiết một bài toán: đề bài (markdown), giới hạn, test mẫu công khai.

        Args:
            problem_id: Id bài toán (lấy từ list_problems).
        """
        _get_scope()
        try:
            async with session_scope() as db:
                row = (
                    await db.execute(
                        sa.text(
                            "SELECT id, title, statement, time_limit_ms, memory_limit_mb, "
                            "checker_type, allowed_languages::text, created_at FROM problems "
                            "WHERE id = :pid AND deleted_at IS NULL"
                        ),
                        {"pid": str(problem_id).strip()},
                    )
                ).fetchone()
                if row is None:
                    return "Không tìm thấy bài toán. Dùng list_problems để lấy id đúng."
                samples = (
                    await db.execute(
                        sa.text(
                            "SELECT ordinal, input_text, expected_output FROM testcases "
                            "WHERE problem_id = :pid AND hidden = false ORDER BY ordinal LIMIT 5"
                        ),
                        {"pid": row[0]},
                    )
                ).fetchall()
                total = (
                    await db.execute(
                        sa.text(
                            "SELECT COUNT(*), COALESCE(SUM(points),0) FROM testcases WHERE problem_id = :pid"
                        ),
                        {"pid": row[0]},
                    )
                ).one()  # COUNT luôn trả đúng một dòng
        except (SQLAlchemyError, ValueError, TypeError) as e:
            return _tool_error("get_problem", e)
        head = (
            f"id={row[0]} | {row[1]}\nGiới hạn: {row[3]}ms, {row[4]}MB, checker={row[5]}, "
            f"ngôn ngữ={row[6]} | {int(total[0])} test (tổng {int(total[1])} điểm; "
            f"input ẩn không hiển thị)\n\n--- Đề bài ---\n{row[2]}"
        )
        if samples:
            sample_text = "\n\n".join(
                f"Test mẫu {s[0]}:\nInput:\n{s[1]}\nOutput mong đợi:\n{s[2]}" for s in samples
            )
            head += f"\n\n--- Test mẫu ---\n{sample_text}"
        return head[:MAX_TOOL_OUTPUT_CHARS]

    @tool
    async def search_statements(query: str, limit: int = 8) -> str:
        """Tìm bài toán theo từ khóa trong tiêu đề hoặc đề bài.

        Args:
            query: Từ khóa tìm kiếm (tiếng Việt hoặc tiếng Anh).
            limit: Số kết quả tối đa (1-20).
        """
        _get_scope()
        like = f"%{str(query).strip()[:120]}%"
        try:
            async with session_scope() as db:
                rows = (
                    await db.execute(
                        sa.text(
                            "SELECT id, title, substring(statement from 1 for 240) FROM problems "
                            "WHERE deleted_at IS NULL AND (title ILIKE :q OR statement ILIKE :q) "
                            "ORDER BY created_at DESC LIMIT :lim"
                        ),
                        {"q": like, "lim": max(1, min(int(limit or 8), 20))},
                    )
                ).fetchall()
        except (SQLAlchemyError, ValueError, TypeError) as e:
            return _tool_error("search_statements", e)
        if not rows:
            return "Không tìm thấy bài toán phù hợp với từ khóa."
        return _join_budgeted([f"- id={r[0]} | {r[1]}\n  {r[2]}…" for r in rows])

    @tool
    async def list_submissions(limit: int = 20, username: str | None = None) -> str:
        """Liệt kê các lần nộp bài (trạng thái, verdict, điểm). Chỉ thấy submission của chính bạn (admin thấy tất cả).

        Args:
            limit: Số kết quả tối đa (1-50).
            username: (chỉ admin) lọc theo username.
        """
        scope = _get_scope()
        try:
            async with session_scope() as db:
                if scope.is_admin:
                    params: dict[str, object] = {"lim": max(1, min(int(limit or 20), 50))}
                    filter_sql = ""
                    if username:
                        filter_sql = "AND u.username ILIKE :uname"
                        params["uname"] = f"%{str(username).strip()[:64]}%"
                    sql = (
                        "SELECT s.id, p.title, u.username, s.language, s.status, s.score, "
                        "s.max_score, s.created_at FROM submissions s "
                        "JOIN problems p ON p.id = s.problem_id "
                        "JOIN users u ON u.id = s.user_id WHERE 1=1 "
                        + filter_sql
                        + " ORDER BY s.created_at DESC LIMIT :lim"
                    )
                else:
                    sql = (
                        "SELECT s.id, p.title, u.username, s.language, s.status, s.score, "
                        "s.max_score, s.created_at FROM submissions s "
                        "JOIN problems p ON p.id = s.problem_id "
                        "JOIN users u ON u.id = s.user_id WHERE s.user_id = :uid "
                        "ORDER BY s.created_at DESC LIMIT :lim"
                    )
                    params = {"uid": scope.user_id, "lim": max(1, min(int(limit or 20), 50))}
                rows = (await db.execute(sa.text(sql), params)).fetchall()
        except (SQLAlchemyError, ValueError, TypeError) as e:
            return _tool_error("list_submissions", e)
        if not rows:
            return "Không có submission nào trong phạm vi này."
        return _join_budgeted(
            [f"- id={r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]}/{r[6]} điểm | {r[7]}" for r in rows]
        )

    @tool
    async def get_submission_result(submission_id: str) -> str:
        """Xem kết quả chi tiết một lần nộp: verdict từng test, thời gian, lỗi biên dịch. Chỉ xem được submission của bạn (admin xem được tất cả).

        Args:
            submission_id: Id submission (lấy từ list_submissions).
        """
        scope = _get_scope()
        sid = str(submission_id).strip()
        try:
            async with session_scope() as db:
                guard = "" if scope.is_admin else "AND s.user_id = :uid"
                params: dict[str, object] = {"sid": sid}
                if not scope.is_admin:
                    params["uid"] = scope.user_id
                head = (
                    await db.execute(
                        sa.text(
                            "SELECT s.id, p.title, u.username, s.language, s.status, s.score, "
                            "s.max_score, s.compile_output, s.created_at FROM submissions s "
                            "JOIN problems p ON p.id = s.problem_id "
                            "JOIN users u ON u.id = s.user_id "
                            "WHERE s.id = :sid " + guard
                        ),
                        params,
                    )
                ).fetchone()
                if head is None:
                    return (
                        "Không tìm thấy submission (hoặc không phải của bạn). "
                        "Dùng list_submissions để lấy id đúng."
                    )
                tests = (
                    await db.execute(
                        sa.text(
                            "SELECT ordinal, verdict, elapsed_ms, points_awarded FROM test_results "
                            "WHERE submission_id = :sid ORDER BY ordinal"
                        ),
                        {"sid": sid},
                    )
                ).fetchall()
        except (SQLAlchemyError, ValueError, TypeError) as e:
            return _tool_error("get_submission_result", e)
        out = (
            f"id={head[0]} | {head[1]} | {head[2]} | {head[3]} | trạng thái={head[4]} | "
            f"{head[5]}/{head[6]} điểm | nộp lúc {head[8]}"
        )
        if head[7]:
            out += f"\n\nLỗi biên dịch:\n{head[7][:1500]}"
        if tests:
            per_test = "\n".join(f"- Test {t[0]}: {t[1]} ({t[2]}ms, {t[3]} điểm)" for t in tests)
            out += f"\n\nKết quả từng test:\n{per_test}"
        else:
            out += "\n\nChưa có kết quả từng test (đang chờ chấm)."
        return out[:MAX_TOOL_OUTPUT_CHARS]

    @tool
    async def get_queue_status() -> str:
        """Xem hàng đợi chấm bài hiện tại (các submission đang chờ/đang chấm)."""
        scope = _get_scope()
        try:
            async with session_scope() as db:
                if scope.is_admin:
                    sql = (
                        "SELECT s.id, p.title, u.username, s.status, s.created_at FROM submissions s "
                        "JOIN problems p ON p.id = s.problem_id JOIN users u ON u.id = s.user_id "
                        "WHERE s.status IN ('QUEUED','COMPILING','RUNNING') ORDER BY s.created_at"
                    )
                    rows = (await db.execute(sa.text(sql))).fetchall()
                else:
                    rows = (
                        await db.execute(
                            sa.text(
                                "SELECT s.id, p.title, u.username, s.status, s.created_at FROM submissions s "
                                "JOIN problems p ON p.id = s.problem_id JOIN users u ON u.id = s.user_id "
                                "WHERE s.status IN ('QUEUED','COMPILING','RUNNING') AND s.user_id = :uid "
                                "ORDER BY s.created_at"
                            ),
                            {"uid": scope.user_id},
                        )
                    ).fetchall()
        except (SQLAlchemyError, ValueError, TypeError) as e:
            return _tool_error("get_queue_status", e)
        if not rows:
            return "Hàng đợi trống — không có bài nào đang chờ chấm."
        return _join_budgeted([f"- {r[0]} | {r[1]} | {r[2]} | {r[3]} | vào lúc {r[4]}" for r in rows])

    @tool
    async def list_generation_jobs(limit: int = 10) -> str:
        """Liệt kê các job sinh testcase (generation jobs) từ hệ thống TestcaseGenerator.

        Args:
            limit: Số job tối đa (1-20).
        """
        try:
            jobs = await testgen.list_generation_jobs(max(1, min(int(limit or 10), 20)))
        except (TestgenUnavailable, ValueError, TypeError) as e:
            return (
                f"Không lấy được danh sách generation job (dịch vụ TestcaseGenerator "
                f"chưa chạy hoặc lỗi: {str(e)[:160]})."
            )
        if not jobs:
            return "Không có generation job nào."
        return _join_budgeted([str(j)[:600] for j in jobs])

    @tool
    async def get_generation_job(job_id: str) -> str:
        """Xem chi tiết một job sinh testcase theo id (trạng thái, tiến độ, kết quả).

        Args:
            job_id: Id của generation job (lấy từ list_generation_jobs).
        """
        try:
            job = await testgen.get_generation_job(str(job_id).strip())
        except (TestgenUnavailable, ValueError, TypeError) as e:
            return f"Lỗi khi truy vấn job: {str(e)[:200]}"
        if job is None:
            return "Không tìm thấy generation job với id này."
        return str(job)[:MAX_TOOL_OUTPUT_CHARS]

    @tool
    async def get_certified_suite(chat_id: str) -> str:
        """Xem bộ testcase đã chứng nhận (certified suite) của một hội thoại sinh test.

        Args:
            chat_id: Id hội thoại trên TestcaseGenerator (lấy từ kết quả job hoặc giao diện chat sinh test).
        """
        try:
            suite = await testgen.get_certified_suite(str(chat_id).strip())
        except (TestgenUnavailable, ValueError, TypeError) as e:
            return f"Lỗi khi truy vấn certified suite: {str(e)[:200]}"
        if suite is None:
            return "Không tìm thấy certified suite cho hội thoại này."
        return str(suite)[:MAX_TOOL_OUTPUT_CHARS]

    return [
        list_problems,
        get_problem,
        search_statements,
        list_submissions,
        get_submission_result,
        get_queue_status,
        list_generation_jobs,
        get_generation_job,
        get_certified_suite,
    ]


TOOL_NAMES = {
    "list_problems",
    "get_problem",
    "search_statements",
    "list_submissions",
    "get_submission_result",
    "get_queue_status",
    "list_generation_jobs",
    "get_generation_job",
    "get_certified_suite",
}
