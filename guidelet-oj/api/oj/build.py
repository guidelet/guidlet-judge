"""Dựng đề người dùng tạo: gọi pipeline e2e (testgen → codegen → chấm) rồi nạp test + lời giải AC vào CSDL."""

import json
import logging
import subprocess
import sys
import threading
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from . import db
from .config import DATA
from .static_files import resolve_inside, resolve_static

log = logging.getLogger("oj.build")
PIPELINE = Path.home() / "e2e-pipeline" / "pipeline.py"
BUILDS = DATA / "builds"
BUILDS.mkdir(parents=True, exist_ok=True)


def statement_md(p: db.Problem) -> str:
    st = p.statement.get("vi") or {}
    s = (
        f"# {p.title_vi}\n\nTime limit: {p.time_limit_ms} ms\nMemory limit: {p.memory_limit_mb} MB\n\n{st.get('legend', '')}\n\n"
        f"## Input\n{st.get('input', '')}\n\n## Output\n{st.get('output', '')}\n\n"
    )
    for k, x in enumerate(p.samples, 1):
        nl = lambda t: t if t.endswith("\n") else t + "\n"
        s += f"## Sample Input {k}\n```\n{nl(x['input'])}```\n\n## Sample Output {k}\n```\n{nl(x['output'])}```\n\n"
    if st.get("note"):
        s += f"## Note\n{st['note']}\n"
    return s


def sample_hint(out: Path, samples: list[dict[str, str]]) -> str:
    """Chạy một lời giải tự sinh trên ví dụ để chỉ ra ví dụ nào có vẻ sai."""
    from . import judge

    try:
        solutions = resolve_inside(out, "run/solutions")
        sols = sorted(solutions.glob("*.cpp")) if solutions is not None else []
        if not sols or not samples:
            return ""
        source = resolve_static(out, sols[0].relative_to(out).as_posix())
        if source is None:
            return ""
        r = judge.evaluate(
            "cpp17",
            source.read_text(),
            [(str(i), x["input"], x["output"]) for i, x in enumerate(samples)],
            3000,
            256,
        )
        diffs = []
        for x in r.get("results", []):
            if x["verdict"] == "WA":
                i = int(x["id"])
                diffs.append(
                    "ví dụ %d: đề ghi %s, lời giải tự sinh in %s"
                    % (i + 1, samples[i]["output"].strip()[:40], (x.get("stdout") or "").strip()[:40])
                )
        return ("Có thể ví dụ sai (" + "; ".join(diffs) + ").") if diffs else ""
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, TypeError):
        log.exception("Không kiểm tra được ví dụ lúc dựng đề")
        return ""


def _set(pid: str, **kw: object) -> None:
    with db.SessionLocal() as s:
        p = s.get(db.Problem, pid)
        for k, v in kw.items():
            setattr(p, k, v)
        s.commit()


def build(pid: str) -> None:
    with db.SessionLocal() as s:
        p = s.get(db.Problem, pid)
        md = statement_md(p)
        slug = p.slug
        tl, ml = p.time_limit_ms, p.memory_limit_mb
    rc: int | str = "chưa chạy"
    try:
        out = resolve_inside(BUILDS, slug)
        if out is None:
            raise ValueError("Thư mục dựng đề không hợp lệ")
        statement = resolve_inside(out, "statement.md")
        run_dir = resolve_inside(out, "run")
        build_log = resolve_inside(out, "build.log")
        if statement is None or run_dir is None or build_log is None:
            raise ValueError("Đường dẫn pipeline dựng đề không hợp lệ")
        out.mkdir(parents=True, exist_ok=True)
        statement.write_text(md)
        _set(pid, status="building", status_note="Đang sinh test và lời giải tham chiếu (khoảng 3–8 phút)")
        cmd = [
            sys.executable,
            str(PIPELINE),
            "--statement",
            str(statement),
            "--problem-id",
            slug.lower(),
            "--out",
            str(run_dir),
            "--time-limit-ms",
            str(tl),
            "--memory-limit-mb",
            str(ml),
            "--approaches",
            "2",
            "--codegen-rounds",
            "2",
        ]
        with build_log.open("w") as log_file:
            rc = subprocess.run(cmd, stdout=log_file, stderr=subprocess.STDOUT).returncode
        state_file = resolve_static(run_dir, "state.json")
        if state_file is None:
            raise ValueError("Không tìm thấy trạng thái pipeline dựng đề hợp lệ")
        st = json.loads(state_file.read_text())
        tests = (st.get("testgen") or {}).get("tests") or []
        ac = next((f for f, r in (st.get("judge_solutions") or {}).items() if r.get("verdict") == "AC"), None)
        if not tests:
            raise RuntimeError("testgen không sinh được test")
        with db.SessionLocal() as s:
            s.query(db.Testcase).filter_by(problem_id=pid).delete()
            for k, t in enumerate(tests, 1):
                s.add(
                    db.Testcase(
                        problem_id=pid, ordinal=k, input_text=t["input"], expected_output=t["expected"]
                    )
                )
            p = s.get(db.Problem, pid)
            p.n_tests = len(tests)
            if ac:
                source = resolve_static(run_dir, ac)
                if source is None:
                    raise ValueError("Tệp lời giải tham chiếu không hợp lệ")
                p.ref_source = source.read_text()
                p.ref_language = "cpp17" if ac.endswith(".cpp") else "python3"
            if ac:
                p.status = "ready"
                p.status_note = f"{len(tests)} test do testgen sinh; có lời giải tham chiếu đã AC"
            else:
                p.status = "draft"
                p.status_note = (
                    "Chưa dựng được bộ test: không lời giải tự sinh nào khớp output của ví dụ. "
                    + sample_hint(out, p.samples)
                    + " Hãy kiểm tra lại ví dụ, sửa đề rồi bấm Dựng lại."
                )
            s.commit()
        from . import rag

        rag.index_problem_async(pid)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, SQLAlchemyError) as e:
        log.exception("build %s", slug)
        _set(
            pid,
            status="draft",
            status_note=f"Dựng bộ test thất bại (mã {rc}): {str(e)[:200]}. Sửa đề rồi thử lại.",
        )


def start(pid: str) -> None:
    threading.Thread(target=build, args=(pid,), daemon=True, name=f"build-{pid}").start()
