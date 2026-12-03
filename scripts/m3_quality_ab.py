"""Compare level-one M3 hints with and without Barem context on smoke submissions."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sqlite3
from statistics import mean
import sys
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
OJ_HOME = Path(os.environ.get("OJ_HOME", ROOT / "guidelet-oj"))
DATA = Path(os.environ.get("OJ_DATA", OJ_HOME / "data"))


def mentions_barem(text, items):
    if not text:
        return False
    words = set(re.findall(r"[^\W\d_]{5,}", text.casefold()))
    cited_lines = {int(number) for number in re.findall(r"\b(?:dòng|lines?)\s+(\d+)", text, re.IGNORECASE)}
    stop_words = {"không", "trong", "những", "khoảng", "thành", "thường", "phần", "kiểm", "chỉnh"}
    for _, start, end, note in items:
        keywords = set(re.findall(r"[^\W\d_]{5,}", note.casefold())) - stop_words
        if any(start <= number <= end for number in cited_lines) or words & keywords:
            return True
    return False


def select_rows(session, db, prefix, maximum):
    query = (session.query(db.Submission, db.User, db.Problem)
             .join(db.User, db.Submission.user_id == db.User.id)
             .join(db.Problem, db.Submission.problem_id == db.Problem.id)
             .filter(db.User.username.startswith(prefix, autoescape=True),
                     db.Submission.quality.is_not(None),
                     db.Submission.verdict.is_not(None))
             .order_by(db.Submission.created_at.desc(), db.Submission.id))
    rows = query.limit(maximum).all()
    if len(rows) > 1 and len({sub.verdict == "AC" for sub, _, _ in rows}) == 1:
        other_verdict = db.Submission.verdict != "AC" if rows[0][0].verdict == "AC" else db.Submission.verdict == "AC"
        other = query.filter(other_verdict).first()
        if other:
            rows[-1] = other
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DATA / "oj.sqlite3")
    parser.add_argument("--out", type=Path, default=Path("/tmp/m3_quality_ab.jsonl"))
    parser.add_argument("--user-prefix", default="smoke-test")
    parser.add_argument("--max", type=int, default=12, choices=range(1, 13), metavar="1–12")
    args = parser.parse_args()
    database = args.db.resolve()
    destination = args.out.resolve()
    if not database.is_file():
        parser.error("không tìm thấy SQLite")
    if destination.is_relative_to(ROOT) or destination == database:
        parser.error("hãy chọn một tệp kết quả ngoài repo và khác tệp SQLite")
    if not args.user_prefix:
        parser.error("tiền tố tài khoản không được rỗng")

    sys.path.insert(0, str(ROOT / "guidelet-oj" / "api"))
    os.environ["OJ_DATA"] = str(database.parent)
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from oj import db, hint

    def connect_readonly():
        conn = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)
        conn.execute("PRAGMA query_only=ON")
        return conn

    engine = create_engine("sqlite://", creator=connect_readonly)
    sessions = sessionmaker(engine, expire_on_commit=False)
    counts = {name: Counter() for name in ("off", "on")}
    times = {name: [] for name in counts}
    try:
        with patch.object(db, "SessionLocal", sessions):
            choice = hint.current()
            reason = ("model quản trị hiện tại không phải M3" if hint.CHOICES.get(choice, {}).get("kind") != "m2"
                      else hint.availability(choice, hint.controller_status()))
            if reason:
                print(f"M3 chưa sẵn sàng: {reason}")
                return 0
            with sessions() as session:
                rows = select_rows(session, db, args.user_prefix, args.max)
            with destination.open("w", encoding="utf-8") as output:
                for index, (sub, user, problem) in enumerate(rows):
                    row = {"submission_id": sub.id, "verdict": sub.verdict}
                    items = hint.quality_items(sub.quality)
                    variants = [("off", "0"), ("on", "1")]
                    if index % 2:
                        variants.reverse()
                    for name, flag in variants:
                        with patch.dict(os.environ, {"OJ_M3_QUALITY_CONTEXT": flag}):
                            text, meta = hint.generate(user, problem, sub.source, sub.language, 1, lambda *_: None,
                                                       submission=sub)
                        match = mentions_barem(text, items)
                        counts[name]["success"] += bool(text and not meta["fallback_reason"])
                        counts[name]["mentions"] += match
                        times[name].append(meta["latency_s"])
                        row[name] = {"text": text, "latency_s": meta["latency_s"], "served_by": meta["served_by"],
                                     "fallback_reason": meta["fallback_reason"], "mentions_barem": match}
                    output.write(json.dumps(row, ensure_ascii=False) + "\n")
        for name, stats in counts.items():
            latency = f"{mean(times[name]):.2f} s" if times[name] else "chưa có lượt"
            print(f"{name}: thành công {stats['success']}/{len(rows)}, độ trễ trung bình {latency}, "
                  f"mentions_barem {stats['mentions']}/{len(rows)}")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
