"""Nạp bank.jsonl vào CSDL (chạy lại được)."""

import json
import sys

from . import db

db.init_db()
n = 0
with db.SessionLocal() as s:
    for line in open(sys.argv[1]):
        r = json.loads(line)
        if s.query(db.Problem).filter_by(slug=r["slug"]).first():
            continue
        vi = r.get("vi") or {}
        p = db.Problem(
            slug=r["slug"],
            title_vi=vi.get("title") or r["en"]["title"],
            title_en=r["en"]["title"],
            statement={
                "vi": {k: vi.get(k, "") for k in ("legend", "input", "output", "note")} if vi else None,
                "en": {k: r["en"].get(k, "") for k in ("legend", "input", "output", "note")},
            },
            samples=r["samples"],
            tags=r["tags"],
            rating=r["rating"],
            time_limit_ms=r["time_limit_ms"],
            memory_limit_mb=r["memory_limit_mb"],
            source_kind="bank",
            source_note=r["source"],
            source_url=r["source_url"],
            license=r["license"],
            ref_language=r["reference"]["language"],
            ref_source=r["reference"]["source"],
            n_tests=len(r["tests"]),
        )
        s.add(p)
        s.flush()
        for k, t in enumerate(r["tests"], 1):
            s.add(db.Testcase(problem_id=p.id, ordinal=k, input_text=t["input"], expected_output=t["output"]))
        n += 1
    s.commit()
print("imported", n)
