from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from . import db


class SubmitReq(BaseModel):
    language: str
    source: str = Field(min_length=1, max_length=65536)

    @field_validator("source", mode="before")
    @classmethod
    def require_source(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            raise PydanticCustomError(
                "empty_source", "Chưa có mã để nộp. Hãy viết mã vào trình soạn thảo trước."
            )
        return value


def _sub(
    x: db.Submission, with_source: bool = False, title: str | None = None, slug: str | None = None
) -> dict[str, object]:
    d: dict[str, object] = {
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
