"""Tiến độ dựng đề: đọc build.log (pipeline e2e) và pipeline.log của job testgen để ước lượng % và bước hiện tại."""

import re
import time
from datetime import datetime
from pathlib import Path

from .build import BUILDS
from .static_files import resolve_inside, resolve_static

TESTGEN_JOBS = Path.home() / "testgen-hyb" / "output" / "api" / "jobs"
# (từ khoá trong pipeline.log của testgen, %, nhãn hiển thị) theo thứ tự xuất hiện
TG_STEPS = [
    ("xây test model", 4, "Phân tích đề, dựng mô hình test"),
    ("sinh code AC", 12, "Sinh lời giải mẫu và validator"),
    ("mutant ban đầu", 22, "Sinh các lời giải sai để thử test"),
    ("baseline theo coverage", 30, "Sinh test cơ bản theo độ phủ"),
    ("top-up", 45, "Bổ sung test"),
    ("thích nghi vòng 2", 55, "Sinh test khó (vòng 2)"),
    ("thích nghi vòng 3", 62, "Sinh test khó (vòng 3)"),
]
STAGES = {
    1: (0, 70, "Sinh test"),
    2: (70, 85, "Sinh lời giải tham chiếu"),
    3: (85, 100, "Chấm lời giải trên bộ test"),
}


def _tail(path: Path | None, n: int = 200) -> list[str]:
    if path is None:
        return []
    try:
        return path.read_text(errors="replace").splitlines()[-n:]
    except OSError:
        return []


def progress(slug: str, status: str) -> dict:
    build_log = resolve_static(BUILDS, f"{slug}/build.log")
    lines = _tail(build_log, 400)
    res = {"status": status, "pct": 0, "stage": None, "step": None, "elapsed_s": None, "log": []}
    if build_log is None or not lines:
        return res
    m0 = re.match(r"\[(\d\d:\d\d:\d\d)\]", lines[0])
    if m0 and status == "building":
        t = datetime.combine(
            datetime.fromtimestamp(build_log.stat().st_ctime).date(),
            datetime.strptime(m0.group(1), "%H:%M:%S").time(),
        )
        res["elapsed_s"] = max(0, int(time.time() - t.timestamp()))
    stage, job = 0, None
    for ln in lines:
        m = re.search(r"\[(\d)/3\]", ln)
        if m:
            stage = max(stage, int(m.group(1)))
        j = re.search(r"testgen job (\S+) đã nhận", ln)
        if j:
            job = j.group(1)
    if status == "ready":
        res.update(pct=100, stage="Xong")
        return res
    if not stage:
        res.update(pct=1, stage="Đang chuẩn bị")
        return res
    lo, hi, name = STAGES[stage]
    pct, step = lo, None
    if stage == 1 and job:
        tasks = resolve_inside(TESTGEN_JOBS, f"{job}/tasks")
        for p in tasks.glob("*/pipeline.log") if tasks is not None else ():
            safe_log = resolve_static(TESTGEN_JOBS, str(p.relative_to(TESTGEN_JOBS.resolve())))
            for ln in _tail(safe_log, 600):
                if "— bắt đầu" not in ln:
                    continue
                for key, val, label in TG_STEPS:
                    if key in ln and val >= pct:
                        pct, step = val, label
    elif stage == 3:
        n = sum("[3/3]   ->" in ln for ln in lines)
        pct = min(hi - 2, lo + 5 * n)
        step = f"Đã chấm {n} lời giải"
    elif stage == 2:
        step = "Mô hình đang viết lời giải"
        pct = lo + (5 if any("codegen vòng 1" in ln for ln in lines) else 0)
    res.update(
        pct=pct,
        stage=f"Bước {stage}/3: {name}",
        step=step,
        log=[re.sub(r"/home/\S+", "…", ln) for ln in lines[-4:]],
    )
    return res
