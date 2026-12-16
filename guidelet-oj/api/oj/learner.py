"""Mô hình người học (RL-1, repo guidelet/guidelet-experiments): PFA mở rộng + ước lượng năng lực trực tuyến.

Hệ số KHOÁ từ run RL-1 GĐ5 (MLflow 977af0f8fdfb45c7b8dde7c8913215c5, model `pfa-global`,
snapshot guidelet/rl1-snapshot-v1 @ 1d0ac36): không fit lại ở đây.
  logit P(AC) = b0 + θ + b_d·d_std + γ·log1p(AC bài khác trước đó) + ρ·log1p(sai bài khác) + b_w·log1p(sai bài này)
θ ~ N(0, ability_sd²); MAP bằng Newton 1 chiều, độ bất định Laplace (giống gx.rl1.online_ability).
Cấp độ = 4 khoảng θ theo ability_edges của bin spec `pfa-main` (sha256 72f12fd3…).

Độ khó đề: giống TrainFirstAttemptBeta (tỷ lệ sai ở lần nộp đầu), nhưng tiên nghiệm Beta lấy từ rating
Codeforces (giả định, ghi rõ) rồi cập nhật bằng lần nộp đầu thật trên Guidelet.
Chọn bài kế tiếp: vùng P(AC) mục tiêu + khám phá ε, ghi log quyết định kèm propensity để sau này học chính sách (bandit/RL).
"""

import json
import math
import random
import time
from dataclasses import dataclass

from . import db
from .config import DATA

P = dict(
    intercept=0.337609409509109,
    b_d=-0.6331095877860705,
    gamma=0.61662694985739,
    rho=-0.473383350000025,
    b_w=-0.47654791118450407,
    ability_sd=0.7663500216489939,
    difficulty_mean=0.34984233190869934,
    difficulty_sd=0.16283909824693532,
)
SOURCE = {
    "repo": "guidelet/guidelet-experiments",
    "run": "977af0f8fdfb45c7b8dde7c8913215c5",
    "model": "pfa-global",
    "snapshot": "guidelet/rl1-snapshot-v1@1d0ac361ed52887ed863234c00b390dc7a4dcd13",
}
EDGES = [-0.8268474494719766, 0.223528336270382, 0.6774206810306327]
LEVELS = [("L1", "Mới bắt đầu"), ("L2", "Cơ bản"), ("L3", "Khá"), ("L4", "Vững")]
MIN_OBS = 5  # dưới mức này chỉ báo "đang xác định"
PRIOR_STRENGTH = 4.0  # số lần nộp giả tương đương của tiên nghiệm theo rating
TARGET = (0.45, 0.80, 0.65)  # vùng P(AC) lần nộp đầu nên luyện, điểm lý tưởng
EPSILON = 0.15  # xác suất khám phá khi chọn bài
DECISIONS = DATA / "learner_decisions.jsonl"
FAIL = {"WA", "TLE", "MLE", "RE"}  # lỗi có ý nghĩa; CE/IE không tính


def sig(x):
    return 1.0 / (1.0 + math.exp(-x))


def rating_prior(rating):
    """Giả định: rating CF 800 → ~15% sai lần đầu, 2000 → ~70%; ngoài khoảng thì kẹp."""
    r = rating or 1400
    return min(0.85, max(0.10, 0.15 + (r - 800) / 1200 * 0.55))


def difficulty_table(s):
    first = {}
    for sub in (
        s.query(db.Submission).filter(db.Submission.status == "done").order_by(db.Submission.created_at)
    ):
        if sub.verdict in ("CE", "IE"):
            continue
        first.setdefault((sub.user_id, sub.problem_id), sub.verdict != "AC")
    agg = {}
    for (_, pid), failed in first.items():
        n, f = agg.get(pid, (0, 0))
        agg[pid] = (n + 1, f + int(failed))
    out = {}
    for p in s.query(db.Problem):
        m = rating_prior(p.rating)
        a, b = m * PRIOR_STRENGTH, (1 - m) * PRIOR_STRENGTH
        n, f = agg.get(p.id, (0, 0))
        d = (f + a) / (n + a + b)
        out[p.id] = {"difficulty": d, "d_std": (d - P["difficulty_mean"]) / P["difficulty_sd"], "n_first": n}
    return out


@dataclass
class State:
    obs: list  # (c_k, y)
    cross_ac: int
    fail_total: int
    fail_by_problem: dict
    solved: set


def observations(s, user_id, diff, *, before=None, through=None):
    st = State([], 0, 0, {}, set())
    query = s.query(db.Submission).filter_by(user_id=user_id, status="done")
    if before is not None:
        query = query.filter(db.Submission.created_at < before)
    if through is not None:
        query = query.filter(db.Submission.created_at <= through)
    for sub in query.order_by(db.Submission.created_at):
        if sub.verdict not in FAIL and sub.verdict != "AC":
            continue
        if sub.problem_id in st.solved:
            continue  # bỏ lượt nộp sau khi đã AC
        within = st.fail_by_problem.get(sub.problem_id, 0)
        cross_f = st.fail_total - within
        d = diff.get(sub.problem_id, {"d_std": 0.0})["d_std"]
        c = (
            P["intercept"]
            + P["b_d"] * d
            + P["gamma"] * math.log1p(st.cross_ac)
            + P["rho"] * math.log1p(cross_f)
            + P["b_w"] * math.log1p(within)
        )
        y = 1 if sub.verdict == "AC" else 0
        st.obs.append((c, y))
        if y:
            st.solved.add(sub.problem_id)
            st.cross_ac += 1
        else:
            st.fail_by_problem[sub.problem_id] = within + 1
            st.fail_total += 1
    return st


def map_theta(obs):
    th, var = 0.0, P["ability_sd"] ** 2
    for _ in range(50):
        g = -th / var
        h = -1.0 / var
        for c, y in obs:
            p = sig(c + th)
            g += y - p
            h -= p * (1 - p)
        step = g / h
        th -= step
        if abs(step) < 1e-10:
            break
    h = 1.0 / var + sum(sig(c + th) * (1 - sig(c + th)) for c, _ in obs)
    return th, 1.0 / math.sqrt(h)


def level_of(theta):
    i = sum(theta >= e for e in EDGES)
    return LEVELS[i]


def predict(theta, st, d_std, within=0):
    """P(AC ở lần nộp kế tiếp, không gợi ý) cho một đề có `within` lần sai trước đó."""
    return sig(
        P["intercept"]
        + theta
        + P["b_d"] * d_std
        + P["gamma"] * math.log1p(st.cross_ac)
        + P["rho"] * math.log1p(st.fail_total - within)
        + P["b_w"] * math.log1p(within)
    )


def _summary(st, theta, sd):
    confident = len(st.obs) >= MIN_OBS
    code, name = level_of(theta) if confident else ("—", "Chưa xếp cấp")
    i = sum(theta >= e for e in EDGES)
    progress = None
    if i < len(EDGES):
        lo = EDGES[i - 1] if i > 0 else EDGES[0] - 1.0
        progress = round(min(1, max(0, (theta - lo) / (EDGES[i] - lo))), 3)
    return {
        "theta": round(theta, 3),
        "theta_sd": round(sd, 3),
        "level": code,
        "level_name": name,
        "n_obs": len(st.obs),
        "confident": confident,
        "progress_to_next": progress,
        "source": SOURCE,
    }


def level_summary(user_id, *, submitted_at=None):
    """Read-only estimate. At a submission, compare both states with the same difficulty table."""
    with db.SessionLocal() as s:
        diff = difficulty_table(s)
        after = observations(s, user_id, diff, through=submitted_at)
        summary = {**_summary(after, *map_theta(after.obs)), "min_obs": MIN_OBS}
        if submitted_at is None:
            return summary
        before = observations(s, user_id, diff, before=submitted_at)
        return summary, {**_summary(before, *map_theta(before.obs)), "min_obs": MIN_OBS}


def assess(user_id, k=3, log_decision=False, context="problems_page"):
    with db.SessionLocal() as s:
        diff = difficulty_table(s)
        st = observations(s, user_id, diff)
        theta, sd = map_theta(st.obs)
        probs = [
            p
            for p in s.query(db.Problem).filter(
                db.Problem.visibility == "public", db.Problem.status == "ready"
            )
        ]
        tried = {sub.problem_id for sub in s.query(db.Submission.problem_id).filter_by(user_id=user_id)}
        cands = []
        for p in probs:
            if p.id in st.solved:
                continue
            within = st.fail_by_problem.get(p.id, 0)
            pac = predict(theta, st, diff[p.id]["d_std"], within)
            cands.append(
                {
                    "slug": p.slug,
                    "title": p.title_vi or p.title_en,
                    "rating": p.rating,
                    "tags": p.tags,
                    "p_ac": round(pac, 3),
                    "in_progress": p.id in tried,
                    "difficulty": round(diff[p.id]["difficulty"], 3),
                }
            )
        lo, hi, ideal = TARGET
        zone = sorted([c for c in cands if lo <= c["p_ac"] <= hi], key=lambda c: abs(c["p_ac"] - ideal))
        if not zone:
            zone = sorted(cands, key=lambda c: abs(c["p_ac"] - ideal))[:15]
        greedy = []
        seen_tags = set()
        for c in zone:  # đa dạng chủ đề trong k bài đầu
            key = tuple(sorted(c["tags"][:2]))
            if key in seen_tags and len(zone) > k * 2:
                continue
            greedy.append(c)
            seen_tags.add(key)
            if len(greedy) >= k:
                break
        explored = False
        picks = list(greedy)
        if log_decision and zone and random.random() < EPSILON:
            pool = [c for c in zone if c not in picks] or zone
            picks[-1 if picks else 0 :] = [random.choice(pool)]
            explored = True
        n_zone = max(1, len(zone))
        out = {**_summary(st, theta, sd), "solved": len(st.solved), "edges": EDGES, "recommendations": picks}
        if log_decision:
            u = s.get(db.User, user_id)
            rec = {
                "ts": time.time(),
                "anon_id": u.anon_id if u else None,
                "context": context,
                "policy": "zpd-target-eps",
                "policy_params": {"target": TARGET, "epsilon": EPSILON, "k": k},
                "theta": theta,
                "theta_sd": sd,
                "n_obs": len(st.obs),
                "shown": [c["slug"] for c in picks],
                "explored": explored,
                "propensity_each": [
                    (1 - EPSILON) + EPSILON / n_zone if c in greedy else EPSILON / n_zone for c in picks
                ],
                "candidates": [{"slug": c["slug"], "p_ac": c["p_ac"]} for c in zone[:20]],
                "model": SOURCE,
            }
            with open(DECISIONS, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return out
