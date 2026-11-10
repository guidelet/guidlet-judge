"""Problems + testcases (F2): duyệt công khai, soạn thảo admin, input ẩn bảo vệ."""

from __future__ import annotations

import io
import re
import zipfile

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ktoxz.deps import get_db
from ktoxz.errors import ApiError
from ktoxz.logging_setup import get_logger
from ktoxz.models import Problem, Testcase, User, new_id, utcnow
from ktoxz.ports import JsonDict
from ktoxz.serializers import problem_dto, testcase_dto
from ktoxz.services.auth_service import require_admin

log = get_logger(__name__)

router = APIRouter(prefix="/api/v1/problems", tags=["problems"])
testcase_router = APIRouter(prefix="/api/v1/testcases", tags=["problems"])

TESTCASE_JSON_LIMIT = 16 * 1024 * 1024
ZIP_LIMIT = 10 * 1024 * 1024
UNZIPPED_LIMIT = 50 * 1024 * 1024
MAX_TESTS_PER_ZIP = 200
_ZIP_NAME_RE = re.compile(r"^(\d+)\.(in|out)$", re.IGNORECASE)


def _require_str(value: object, field: str, max_len: int = 100_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError("VALIDATION_ERROR", f"{field} là bắt buộc", 400)
    if len(value.encode("utf-8")) > max_len:
        raise ApiError("VALIDATION_ERROR", f"{field} vượt quá giới hạn", 400)
    return value.strip()


def _positive_int(value: object, fallback: int, mn: int, mx: int, field: str) -> int:
    raw = fallback if value is None else value
    try:
        parsed: int = int(raw)  # type: ignore[call-overload]  # value đến từ JSON, int() tự ném TypeError/ValueError nếu sai kiểu
    except (TypeError, ValueError):
        raise ApiError("VALIDATION_ERROR", f"{field} phải từ {mn} đến {mx}", 400) from None
    if parsed < mn or parsed > mx:
        raise ApiError("VALIDATION_ERROR", f"{field} phải từ {mn} đến {mx}", 400)
    return parsed


async def get_problem(db: AsyncSession, problem_id: str) -> Problem | None:
    r = await db.execute(select(Problem).where(Problem.id == problem_id, Problem.deleted_at.is_(None)))
    return r.scalar_one_or_none()


async def _stats(db: AsyncSession, problem_id: str) -> tuple[int, int]:
    r = await db.execute(
        select(func.count(), func.coalesce(func.sum(Testcase.points), 0)).where(
            Testcase.problem_id == problem_id
        )
    )
    count, points = r.one()
    return int(count), int(points)


class ProblemBody(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    statement: str = Field(min_length=1)
    timeLimitMs: int | None = None
    memoryLimitMb: int | None = None
    checkerType: str | None = None
    allowedLanguages: list[str] | None = None


class ProblemPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    statement: str | None = Field(default=None, min_length=1)
    timeLimitMs: int | None = None
    memoryLimitMb: int | None = None
    checkerType: str | None = None
    allowedLanguages: list[str] | None = None


class TestcaseBody(BaseModel):
    ordinal: int = Field(ge=1, le=1_000_000)
    input: str = ""
    expectedOutput: str = ""
    visibility: str = "hidden"
    points: int = Field(default=1, ge=0, le=1_000_000)


class TestcasePatch(BaseModel):
    ordinal: int | None = Field(default=None, ge=1, le=1_000_000)
    input: str | None = None
    expectedOutput: str | None = None
    visibility: str | None = None
    points: int | None = Field(default=None, ge=0, le=1_000_000)


@router.get("")
async def list_problems(db: AsyncSession = Depends(get_db)) -> JsonDict:
    r = await db.execute(
        select(Problem, func.count(Testcase.id), func.coalesce(func.sum(Testcase.points), 0))
        .outerjoin(Testcase, Testcase.problem_id == Problem.id)
        .where(Problem.deleted_at.is_(None))
        .group_by(Problem.id)
        .order_by(Problem.created_at.desc())
    )
    return {
        "problems": [
            problem_dto(p, test_count=count, total_points=int(points)) for p, count, points in r.fetchall()
        ]
    }


@router.post("", status_code=201)
async def create_problem(
    body: ProblemBody,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    problem = Problem(
        id=new_id("prb"),
        title=_require_str(body.title, "title", 200),
        statement=_require_str(body.statement, "statement"),
        time_limit_ms=_positive_int(body.timeLimitMs, 1000, 50, 30_000, "timeLimitMs"),
        memory_limit_mb=_positive_int(body.memoryLimitMb, 256, 16, 2048, "memoryLimitMb"),
        checker_type="exact" if body.checkerType == "exact" else "token",
        allowed_languages=body.allowedLanguages or [],
    )
    problem.slug = problem.id
    db.add(problem)
    await db.commit()
    return {"problem": problem_dto(problem)}


@router.get("/{problem_id}")
async def get_problem_detail(problem_id: str, db: AsyncSession = Depends(get_db)) -> JsonDict:
    problem = await get_problem(db, problem_id)
    if problem is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy bài toán", 404)
    count, points = await _stats(db, problem.id)
    r = await db.execute(
        select(Testcase)
        .where(Testcase.problem_id == problem.id, Testcase.hidden.is_(False))
        .order_by(Testcase.ordinal)
    )
    samples = [testcase_dto(t) for t in r.scalars().all()]
    return {"problem": problem_dto(problem, test_count=count, total_points=points, samples=samples)}


@router.patch("/{problem_id}")
async def update_problem(
    problem_id: str,
    body: ProblemPatch,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    problem = await get_problem(db, problem_id)
    if problem is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy bài toán", 404)
    if body.title is not None:
        problem.title = _require_str(body.title, "title", 200)
    if body.statement is not None:
        problem.statement = _require_str(body.statement, "statement")
    problem.time_limit_ms = _positive_int(body.timeLimitMs, problem.time_limit_ms, 50, 30_000, "timeLimitMs")
    problem.memory_limit_mb = _positive_int(
        body.memoryLimitMb, problem.memory_limit_mb, 16, 2048, "memoryLimitMb"
    )
    if body.checkerType is not None:
        if body.checkerType not in ("exact", "token"):
            raise ApiError("VALIDATION_ERROR", "checkerType phải là exact hoặc token", 400)
        problem.checker_type = body.checkerType
    if body.allowedLanguages is not None:
        problem.allowed_languages = body.allowedLanguages
    problem.updated_at = utcnow()
    await db.commit()
    return {"problem": problem_dto(problem)}


@router.delete("/{problem_id}")
async def delete_problem(
    problem_id: str,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    problem = await get_problem(db, problem_id)
    if problem is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy bài toán", 404)
    problem.deleted_at = utcnow()
    problem.updated_at = utcnow()
    await db.commit()
    return {"deleted": True}


@router.get("/{problem_id}/testcases")
async def list_testcases(
    problem_id: str,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    problem = await get_problem(db, problem_id)
    if problem is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy bài toán", 404)
    r = await db.execute(select(Testcase).where(Testcase.problem_id == problem.id).order_by(Testcase.ordinal))
    return {"testcases": [testcase_dto(t) for t in r.scalars().all()]}


@router.post("/{problem_id}/testcases", status_code=201)
async def create_testcase(
    problem_id: str,
    body: TestcaseBody,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    problem = await get_problem(db, problem_id)
    if problem is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy bài toán", 404)
    if (
        len(body.input.encode("utf-8")) > TESTCASE_JSON_LIMIT
        or len(body.expectedOutput.encode("utf-8")) > TESTCASE_JSON_LIMIT
    ):
        raise ApiError("VALIDATION_ERROR", "Testcase vượt quá giới hạn dung lượng", 400)
    testcase = Testcase(
        id=new_id("tst"),
        problem_id=problem.id,
        ordinal=body.ordinal,
        input_text=body.input,
        expected_output=body.expectedOutput,
        hidden=body.visibility != "sample",
        points=body.points,
    )
    db.add(testcase)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ApiError("ORDINAL_EXISTS", f"Testcase số {body.ordinal} đã tồn tại", 409) from None
    return {"testcase": testcase_dto(testcase)}


def parse_testcase_zip(data: bytes) -> list[tuple[int, str, str]]:
    """ZIP phẳng chứa các cặp NN.in/NN.out — trả danh sách (ordinal, input, output)."""
    if len(data) > ZIP_LIMIT:
        raise ApiError("ZIP_TOO_LARGE", "File ZIP vượt quá 10 MB", 413)
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ApiError("INVALID_ZIP", "Không đọc được file ZIP", 400) from None

    pairs: dict[int, dict[str, str]] = {}
    total_bytes = 0
    for name in archive.namelist():
        if name.endswith("/"):
            continue
        if "/" in name or "\\" in name:
            raise ApiError("INVALID_ZIP_LAYOUT", "ZIP không được chứa thư mục con", 400)
        match = _ZIP_NAME_RE.match(name)
        if not match:
            raise ApiError(
                "INVALID_ZIP_FILE",
                f"File không hợp lệ: {name}. Chỉ chấp nhận 01.in và 01.out",
                400,
            )
        ordinal = int(match.group(1))
        if ordinal < 1:
            raise ApiError("INVALID_TEST_NUMBER", f"Số testcase không hợp lệ: {name}", 400)
        content = archive.read(name).decode("utf-8", errors="strict")
        total_bytes += len(content.encode("utf-8"))
        if total_bytes > UNZIPPED_LIMIT:
            raise ApiError("ZIP_TOO_LARGE", "Dữ liệu sau giải nén vượt quá 50 MB", 413)
        side = match.group(2).lower()
        pair = pairs.setdefault(ordinal, {})
        if side in pair:
            raise ApiError("DUPLICATE_TEST_FILE", f"Trùng testcase số {ordinal}", 400)
        pair[side] = content

    if not pairs:
        raise ApiError("EMPTY_ZIP", "ZIP không có testcase", 400)
    if len(pairs) > MAX_TESTS_PER_ZIP:
        raise ApiError("TOO_MANY_TESTS", f"Mỗi ZIP tối đa {MAX_TESTS_PER_ZIP} testcase", 400)
    for ordinal, pair in pairs.items():
        if "in" not in pair or "out" not in pair:
            raise ApiError("INCOMPLETE_TEST_PAIR", f"Test {ordinal} phải có đủ file .in và .out", 400)
    return sorted((ordinal, pair["in"], pair["out"]) for ordinal, pair in pairs.items())


@router.post("/{problem_id}/testcases/bulk", status_code=201)
async def bulk_import_testcases(
    problem_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    problem = await get_problem(db, problem_id)
    if problem is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy bài toán", 404)
    data = await request.body()
    pairs = parse_testcase_zip(data)

    r = await db.execute(select(Testcase).where(Testcase.problem_id == problem.id))
    by_ordinal = {t.ordinal: t for t in r.scalars().all()}
    created = updated = 0
    for ordinal, input_text, expected in pairs:
        existing = by_ordinal.get(ordinal)
        if existing is not None:
            existing.input_text = input_text
            existing.expected_output = expected
            updated += 1
        else:
            db.add(
                Testcase(
                    id=new_id("tst"),
                    problem_id=problem.id,
                    ordinal=ordinal,
                    input_text=input_text,
                    expected_output=expected,
                    hidden=True,
                    points=1,
                )
            )
            created += 1
    await db.commit()
    return {"imported": len(pairs), "created": created, "updated": updated}


@testcase_router.patch("/{testcase_id}")
async def update_testcase(
    testcase_id: str,
    body: TestcasePatch,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    r = await db.execute(select(Testcase).where(Testcase.id == testcase_id))
    testcase = r.scalar_one_or_none()
    if testcase is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy testcase", 404)
    if body.visibility is not None:
        if body.visibility not in ("sample", "hidden"):
            raise ApiError("VALIDATION_ERROR", "visibility phải là sample hoặc hidden", 400)
        testcase.hidden = body.visibility == "hidden"
    if body.points is not None:
        testcase.points = body.points
    if body.ordinal is not None:
        testcase.ordinal = body.ordinal
    if body.input is not None:
        testcase.input_text = body.input
    if body.expectedOutput is not None:
        testcase.expected_output = body.expectedOutput
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise ApiError("ORDINAL_EXISTS", f"Testcase số {testcase.ordinal} đã tồn tại", 409) from None
    return {"testcase": testcase_dto(testcase)}


@testcase_router.delete("/{testcase_id}")
async def delete_testcase(
    testcase_id: str,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> JsonDict:
    r = await db.execute(select(Testcase).where(Testcase.id == testcase_id))
    testcase = r.scalar_one_or_none()
    if testcase is None:
        raise ApiError("NOT_FOUND", "Không tìm thấy testcase", 404)
    await db.delete(testcase)
    await db.commit()
    return {"deleted": True}
