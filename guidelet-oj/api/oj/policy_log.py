"""Nối PolicyService (RL-1 GĐ5) ở chế độ CHỈ GHI LOG.

Theo docs/rl1_policy_service_integration.md của guidelet-experiments:
- request_origin="proactive_on_failure": nhánh mặc định `reference` = NONE+guard, luôn executed_action=0,
  propensity=1 (thí nghiệm threshold TẮT). Người học không thấy gì khác.
- request_origin="student_requested": bỏ qua chính sách (bypassed_policy=true), ghi đúng mức người học xin;
  các dòng này phải LOẠI khỏi phân tích off-policy.
Log append-only, tách khỏi CSDL: data/rl1_policy_decisions.jsonl.
"""

import json, math, time, threading
from datetime import datetime, timezone
from .config import DATA
from . import db, learner

LOG = DATA / "rl1_policy_decisions.jsonl"
POLICY_VERSION = "rl1-gd5-v1"
ARTIFACT_SHA256 = (
    "c00b7cfa1a60fb2387bb2e0be3a3ec910a4a22cecdcda9962d8057e8e349923b"  # guidelet/rl1-gd5-policy-v1 @ 1cad507
)
_lock = threading.Lock()


def _write(rec):
    with _lock, open(LOG, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _context(s, user_id, problem_id):
    diff = learner.difficulty_table(s)
    st = learner.observations(s, user_id, diff)
    theta, sd = learner.map_theta(st.obs)
    within = st.fail_by_problem.get(problem_id, 0)
    d_std = diff.get(problem_id, {"d_std": 0.0})["d_std"]
    p_ac = learner.predict(theta, st, d_std, within)
    return {
        "difficulty_std": round(d_std, 4),
        "meaningful_failures": within,
        "cross_successes": st.cross_ac,
        "cross_failures": st.fail_total - within,
        "theta_hat": round(theta, 4),
        "theta_sd": round(sd, 4),
        "p_ac_no_hint": round(p_ac, 4),
    }


def _base(user, problem, origin, ctx):
    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "learner_id": user.anon_id,
        "problem_id": problem.slug,
        "request_origin": origin,
        **ctx,
        "policy_version": POLICY_VERSION,
        "artifact_sha256": ARTIFACT_SHA256,
        "mode": "log_only",
        "learner_model": learner.SOURCE,
    }


def proactive_on_failure(user_id, problem_id, submission_id, verdict):
    """Gọi sau mỗi bài nộp sai có ý nghĩa. NONE+guard: luôn 0, chỉ ghi log."""
    try:
        with db.SessionLocal() as s:
            u, p = s.get(db.User, user_id), s.get(db.Problem, problem_id)
            ctx = _context(s, user_id, problem_id)
        mf = ctx["meaningful_failures"]
        eligible = [a for a in range(5) if a <= mf and not (ctx["p_ac_no_hint"] >= 0.85 and a > 1)]
        _write(
            {
                **_base(u, p, "proactive_on_failure", ctx),
                "submission_id": submission_id,
                "verdict": verdict,
                "policy_applied": True,
                "bypassed_policy": False,
                "arm": "reference",
                "policy_name": "none_guard",
                "gate_label": None,
                "proposed_action": 0,
                "executed_action": 0,
                "action_probabilities": [1.0, 0, 0, 0, 0],
                "action_scores": None,
                "propensity": 1.0,
                "assignment_probability": None,
                "fallback_reason": None,
                "pedagogical_clamped": False,
                "eligible_actions": eligible,
                "shown_to_learner": False,
            }
        )
    except Exception:
        pass  # log không được làm hỏng việc chấm


def student_requested(user_id, problem_id, level, mode):
    """Người học tự xin gợi ý: bỏ qua chính sách, ghi đúng mức xin (loại khỏi OPE)."""
    try:
        with db.SessionLocal() as s:
            u, p = s.get(db.User, user_id), s.get(db.Problem, problem_id)
            ctx = _context(s, user_id, problem_id)
        _write(
            {
                **_base(u, p, "student_requested", ctx),
                "requested_hint_level": level,
                "assistant_mode": mode,
                "policy_applied": False,
                "bypassed_policy": True,
                "bypass_reason": "student_requested",
                "executed_action": level,
                "propensity": 1.0,
                "exclude_from_ope": True,
            }
        )
    except Exception:
        pass
