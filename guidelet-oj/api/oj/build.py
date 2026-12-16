"""Dựng đề người dùng tạo: gọi pipeline e2e (testgen → codegen → chấm) rồi nạp test + lời giải AC vào CSDL."""

import json, subprocess, threading, time, logging, sys
from pathlib import Path
from .config import DATA
from . import db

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


def sample_hint(out, samples):
    """Chạy một lời giải tự sinh trên ví dụ để chỉ ra ví dụ nào có vẻ sai."""
    from . import judge

    try:
        sols = sorted((out / "run" / "solutions").glob("*.cpp"))
        if not sols or not samples:
            return ""
        r = judge.evaluate(
            "cpp17",
            sols[0].read_text(),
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
    except Exception:
        return ""


def _set(pid, **kw):
    with db.SessionLocal() as s:
        p = s.get(db.Problem, pid)
        for k, v in kw.items():
            setattr(p, k, v)
        s.commit()


def build(pid):
    with db.SessionLocal() as s:
        p = s.get(db.Problem, pid)
        md = statement_md(p)
        slug = p.slug
        tl, ml = p.time_limit_ms, p.memory_limit_mb
    out = BUILDS / slug
    out.mkdir(parents=True, exist_ok=True)
    (out / "statement.md").write_text(md)
    _set(pid, status="building", status_note="Đang sinh test và lời giải tham chiếu (khoảng 3–8 phút)")
    cmd = [
        sys.executable,
        str(PIPELINE),
        "--statement",
        str(out / "statement.md"),
        "--problem-id",
        slug.lower(),
        "--out",
        str(out / "run"),
        "--time-limit-ms",
        str(tl),
        "--memory-limit-mb",
        str(ml),
        "--approaches",
        "2",
        "--codegen-rounds",
        "2",
    ]
    with open(out / "build.log", "w") as lf:
        rc = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT).returncode
    try:
        st = json.loads((out / "run" / "state.json").read_text())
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
                p.ref_source = (out / "run" / ac).read_text()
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
    except Exception as e:
        log.exception("build %s", slug)
        _set(
            pid,
            status="draft",
            status_note=f"Dựng bộ test thất bại (mã {rc}): {str(e)[:200]}. Sửa đề rồi thử lại.",
        )


def start(pid):
    threading.Thread(target=build, args=(pid,), daemon=True, name=f"build-{pid}").start()
