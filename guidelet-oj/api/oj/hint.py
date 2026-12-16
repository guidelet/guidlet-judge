"""Sinh gợi ý bằng model M2 (guidelet-experiments, prompt m2-pilot-v1), có chọn model trong Quản trị.

Quy trình giống lúc đánh giá M2: (1) chạy code trên ví dụ để có bằng chứng đã kiểm chứng,
(2) gemma4 chẩn đoán lỗi (diagnose prompt, không đưa cách sửa), (3) model hint được chọn viết gợi ý mức L1–L4.
Model M2 chạy trên A6000 (vLLM + LoRA), gpu3 gọi qua đường hầm SSH 127.0.0.1:8111/8112; điều khiển nạp model qua :8113.
"""

import json
import logging
import threading
import time
import urllib.request
from pathlib import Path

from . import db, judge, xai
from .config import DATA, MODEL, OLLAMA_URL, env_flag

PROMPTS = Path(__file__).parent / "prompts" / "m2-pilot-v1"
CTL = "http://127.0.0.1:8113"
CHOICES = {
    "gemma4-cloud": {"label": "gemma4:31b-cloud (trợ lý chung)", "kind": "agent"},
    "m2-hint-sealion-27b": {
        "label": "M2 SEA-LION 27B + QLoRA (A6000)",
        "kind": "m2",
        "url": "http://127.0.0.1:8112",
        "hf": "guidelet/m2-hint-sealion-27b-qlora",
    },
    "m2-hint-gemma4-e4b": {
        "label": "M2 Gemma 4 E4B + LoRA (A6000)",
        "kind": "m2",
        "url": "http://127.0.0.1:8111",
        "hf": "guidelet/m2-hint-gemma4-e4b-lora",
    },
}
LANG = {"cpp17": "C++", "cpp20": "C++", "c": "C", "python3": "Python 3", "java": "Java"}


def current():
    return db.get_setting("hint_model", "gemma4-cloud")


SWITCH_LOG = (
    DATA / "hint-switch.log"
)  # log chuyển model, xem trên gpu3: tail -f ~/guidelet-oj/data/hint-switch.log


def glog(msg, host="gpu3", ts=None, level="info"):
    with open(SWITCH_LOG, "a") as f:
        f.write(f"{ts or time.strftime('%Y-%m-%d %H:%M:%S')} [{host}] {level.upper():5} {msg}\n")


def sync_log():
    """Kéo log của bộ điều khiển A6000 về file trên gpu3 (theo số thứ tự, không ghi trùng)."""
    try:
        after = int(db.get_setting("hint_ctl_seq", "0"))
        rows = ctl(f"/log?after={after}")
        if rows and rows[0]["seq"] > after + 1 and after:
            glog(f"(bỏ lỡ {rows[0]['seq'] - after - 1} dòng: bộ điều khiển A6000 đã khởi động lại)", "gpu3")
        for e in rows:
            glog(e["msg"], "a6000", e["ts"], e.get("level", "info"))
        if rows:
            db.set_setting("hint_ctl_seq", str(rows[-1]["seq"]))
        elif after and not rows:
            pass
    except Exception as e:
        pass


def log_tail(n=14):
    try:
        return SWITCH_LOG.read_text().splitlines()[-n:]
    except FileNotFoundError:
        return []


def start_log_sync():
    def loop():
        while True:
            sync_log()
            time.sleep(10)

    threading.Thread(target=loop, daemon=True, name="hint-log-sync").start()


def ctl(path, body=None, timeout=8):
    req = urllib.request.Request(
        CTL + path,
        data=json.dumps(body).encode() if body is not None else None,
        method="POST" if body is not None else "GET",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


_status_lock = threading.Lock()
_status_cache = (float("-inf"), {})


def controller_status(*, refresh=False):
    global _status_cache
    with _status_lock:
        at, remote = _status_cache
        if refresh or time.monotonic() - at >= 10:
            try:
                remote = ctl("/status")
                if not isinstance(remote, dict):
                    remote = {"error": "Trạng thái A6000 không hợp lệ"}
            except Exception:
                remote = {"error": "Không kết nối được A6000"}
            _status_cache = (time.monotonic(), remote)
        return remote


def availability(choice, remote):
    if choice == "gemma4-cloud":
        return None
    state = remote.get(choice)
    if not isinstance(state, dict) or "ready" not in state:
        return "m2_unavailable"
    return None if state["ready"] else "m2_not_ready"


def loading():
    choice = current()
    return choice != "gemma4-cloud" and availability(choice, controller_status()) == "m2_not_ready"


def status(*, refresh=False):
    sync_log()
    remote = controller_status(refresh=refresh)
    choice = current()
    return {
        "current": choice,
        "m3_loading": availability(choice, remote) == "m2_not_ready",
        "choices": [
            {
                "id": k,
                **{x: y for x, y in v.items() if x != "url"},
                "ready": True
                if v["kind"] == "agent"
                else bool(isinstance(remote, dict) and remote.get(k, {}).get("ready")),
                "loading": v["kind"] == "m2"
                and isinstance(remote, dict)
                and remote.get(k, {}).get("unit") in ("active", "activating")
                and not remote.get(k, {}).get("ready"),
            }
            for k, v in CHOICES.items()
        ],
        "a6000": remote,
        "log": log_tail(),
    }


def select(model, actor="?"):
    if model not in CHOICES:
        raise ValueError("model không hợp lệ")
    old = current()
    db.set_setting("hint_model", model)
    glog(f"{actor} chọn model sinh gợi ý: {old} -> {model}")
    target = model if CHOICES[model]["kind"] == "m2" else "none"
    glog(f"gửi lệnh tới A6000: activate {target}")
    try:
        ctl("/activate", {"model": target}, timeout=20)
    except Exception as e:
        glog(f"không gửi được lệnh tới A6000: {str(e)[:120]}", level="error")
        raise
    return status(refresh=True)


def fill(name, *, template=None, **kw):
    t = (PROMPTS / name).read_text(encoding="utf-8") if template is None else template
    for k, v in kw.items():
        t = t.replace("{{" + k + "}}", v)
    return t


def chat(url, model, messages, temperature=0.2, max_tokens=2048, timeout=240, extra=None):
    body = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        **(extra or {}),
    }
    req = urllib.request.Request(
        url + "/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)["choices"][0]["message"]["content"] or ""


def last_json(text):
    if not isinstance(text, str):
        return None
    decoder = json.JSONDecoder()
    last = None
    offset = 0
    while (start := text.find("{", offset)) != -1:
        try:
            obj, end = decoder.raw_decode(text, start)
        except ValueError:
            offset = start + 1
            continue
        if "status" in obj:
            last = obj
        offset = end
    return last


def _latest_submission(session, user_id, problem_id):
    return (
        session.query(db.Submission)
        .filter_by(user_id=user_id, problem_id=problem_id)
        .order_by(db.Submission.created_at.desc())
        .first()
    )


def quality_items(quality):
    """Return the line ranges and unchanged notes eligible for the M3 prompt."""
    if not quality:
        return []
    items = []
    for level, severity in [(1, "systemic problems"), (2, "local problems")]:
        for key, name in [("B1", "structure"), ("B2", "naming and clarity"), ("B3", "presentation")]:
            criterion = quality.get(key) or {}
            if criterion.get("level") != level:
                continue
            for entry in criterion.get("evidence") or []:
                line = entry["line"]
                end = entry.get("end") or line
                note = entry["note"]
                if (
                    not note.strip()
                    or len(note.splitlines()) != 1
                    or "\n" in note
                    or "\r" in note
                    or "```" in note
                ):
                    continue
                items.append((f"{key} {name}: level {level} ({severity})", line, end, note))
                if len(items) == 6:
                    return items
    return items


def _normalize_quality_source(code):
    lines = code.replace("\r\n", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).rstrip("\n")


def _quality_evidence(user_id, problem_id, code, submission):
    if not env_flag("OJ_M3_QUALITY_CONTEXT", "0"):
        return [], None
    if submission is None:
        with db.SessionLocal() as s:
            submission = _latest_submission(s, user_id, problem_id)
    if submission is None:
        return [], None
    if _normalize_quality_source(submission.source) != _normalize_quality_source(code):
        return [], "code_changed"
    return quality_items(submission.quality), None


def evidence(user_id, p, code, language, *, submission=None):
    lines, verdict = [], None
    try:
        r = judge.evaluate(
            language,
            code,
            [(str(i), s["input"], s["output"]) for i, s in enumerate(p.samples)],
            p.time_limit_ms,
            p.memory_limit_mb,
        )
        if r.get("compileError"):
            verdict = "CE"
            lines.append("Compilation error:\n" + r["compileError"][:1500])
        for x in r.get("results", []):
            i = int(x["id"])
            if x["verdict"] != "AC":
                verdict = verdict or x["verdict"]
                lines.append(
                    f"[E{i + 1}] sample {i + 1}: verdict {x['verdict']}\ninput:\n{p.samples[i]['input'][:600]}\nexpected:\n{p.samples[i]['output'][:300]}\nactual:\n{(x.get('stdout') or '')[:300]}"
                )
            else:
                lines.append(f"[E{i + 1}] sample {i + 1}: AC")
    except Exception as e:
        lines.append(f"(không chạy được ví dụ: {str(e)[:100]})")
    with db.SessionLocal() as s:
        sub = submission or _latest_submission(s, user_id, p.id)
        if sub and sub.verdict:
            bad = next((t for t in sub.results if t["verdict"] != "AC"), None)
            lines.append(
                f"[S] latest submission: {sub.verdict}, passed {sub.passed}/{sub.total} tests"
                + (f", first failing hidden test #{bad['test']}" if bad else "")
            )
            verdict = verdict or (sub.verdict if sub.verdict != "AC" else None)
    return verdict, "\n\n".join(lines) or "null"


def generate(user, p, code, language, level, emit, *, submission=None):
    if not xai.env_enabled():
        return _generate(user, p, code, language, level, emit, submission=submission)
    with xai.hint_in_progress():
        return _generate(user, p, code, language, level, emit, submission=submission)


def _generate(user, p, code, language, level, emit, *, submission=None):
    """Trả (hint_text, meta). level: 1..4."""
    choice = current()
    cfg = CHOICES.get(choice, {})
    t0 = time.monotonic()
    lv = f"L{max(1, min(4, level))}"
    meta = {
        "hint_model": choice,
        "hf": cfg.get("hf"),
        "level": lv,
        "prompt_version": "m2-pilot-v1",
        "served_by": "fallback:agent",
        "fallback_reason": None,
        "latency_s": 0,
        "quality_context": False,
        "quality_items": 0,
    }
    if choice == "gemma4-cloud":
        return None, meta
    reason = availability(choice, controller_status())
    if reason:
        meta.update(fallback_reason=reason, latency_s=round(time.monotonic() - t0, 1))
        return None, meta
    st = (p.statement or {}).get("en") or (p.statement or {}).get("vi") or {}
    prob = (
        f"{p.title_en or p.title_vi}\n\n{st.get('legend', '')}\n\nInput\n{st.get('input', '')}\n\nOutput\n{st.get('output', '')}\n\n"
        + "\n".join(
            f"Sample {i + 1} input:\n{s['input']}\nSample {i + 1} output:\n{s['output']}"
            for i, s in enumerate(p.samples[:3])
        )
        + f"\n\nTime limit {p.time_limit_ms} ms, memory limit {p.memory_limit_mb} MB."
    )
    numbered = "\n".join(f"{i:>3}| {l}" for i, l in enumerate(code.splitlines(), 1))
    lang = LANG.get(language, language)
    emit("tool", {"name": "hint_evidence", "status": "started"})
    verdict, ev = evidence(user.id, p, code, language, submission=submission)
    emit(
        "tool",
        {"name": "hint_evidence", "status": "finished", "summary": verdict or "không thấy lỗi ở ví dụ"},
    )
    emit("tool", {"name": "hint_diagnose", "status": "started"})
    try:
        d_txt = chat(
            OLLAMA_URL,
            MODEL,
            [
                {"role": "system", "content": fill("diagnose_system.txt", language=lang)},
                {
                    "role": "user",
                    "content": fill(
                        "diagnose_user.txt",
                        problem_statement_including_constraints_and_samples=prob,
                        numbered_student_code=numbered,
                        verdict_or_null=verdict or "null",
                        evidence_or_null=ev,
                    ),
                },
            ],
            temperature=0.2,
            max_tokens=1024,
        )
        diag = last_json(d_txt) or {"status": "uncertain"}
    except Exception as e:
        diag = {"status": "uncertain", "error": str(e)[:100]}
    emit("tool", {"name": "hint_diagnose", "status": "finished", "summary": diag.get("status", "?")})
    target = f"{diag.get('issue_id', 'unknown')}: {diag.get('relevant_region', '')}".strip()
    emit("tool", {"name": "hint_generate", "status": "started", "model": choice})
    meta.update(diagnosis=diag, verdict=verdict)
    try:
        items, skipped = _quality_evidence(user.id, p.id, code, submission)
        if skipped:
            meta["quality_skipped"] = skipped
        hint_ev = ev
        if items:
            rows = ["[Q] automatic code-quality estimate (may be wrong; style only, not correctness)"]
            for index, (label, line, end, note) in enumerate(items, 1):
                location = f"line {line}" if line == end else f"lines {line}-{end}"
                rows.append(f"[Q{index}] {label} · {location}: {note}")
            hint_ev += "\n\n" + "\n".join(rows)
            meta.update(quality_context=True, quality_items=len(items))
        fields = dict(
            problem_statement_including_constraints_and_samples=prob,
            numbered_student_code=numbered,
            verdict_or_null=verdict or "null",
            evidence_or_null=hint_ev,
            issue_id_and_relevant_region_without_a_repair=target,
            validated_diagnostic_record=json.dumps(diag, ensure_ascii=False),
            level=lv,
        )
        system = fill("hint_system.txt", language=lang)
        template = (PROMPTS / "hint_user.txt").read_text(encoding="utf-8") if xai.enabled() else None
        messages = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": fill("hint_user.txt", template=template, **fields)
                if template is not None
                else fill("hint_user.txt", **fields),
            },
        ]
        h_txt = chat(cfg["url"], choice, messages, extra={"chat_template_kwargs": xai.TEMPLATE_OPTIONS})
        out = last_json(h_txt)
    except Exception as e:
        emit("tool", {"name": "hint_generate", "status": "finished", "summary": "Lỗi mô hình gợi ý"})
        meta.update(
            error=type(e).__name__, fallback_reason="m2_error", latency_s=round(time.monotonic() - t0, 1)
        )
        return None, meta
    if out is None:
        raw = h_txt if isinstance(h_txt, str) else json.dumps(h_txt, ensure_ascii=False)
        meta.update(
            fallback_reason="parse_error", raw_length=len(raw), latency_s=round(time.monotonic() - t0, 1)
        )
        if user.consent_training and not meta["quality_context"]:
            meta["raw_preview"] = raw[:200]
        emit(
            "tool",
            {"name": "hint_generate", "status": "finished", "summary": "Không đọc được kết quả mô hình"},
        )
        return None, meta
    meta.update(raw_status=out.get("status"), latency_s=round(time.monotonic() - t0, 1))
    emit(
        "tool",
        {"name": "hint_generate", "status": "finished", "summary": f"{cfg['label']} · {meta['latency_s']} s"},
    )
    if out.get("status") == "ok" and isinstance(out.get("hint"), str) and out["hint"].strip():
        meta["served_by"] = f"m2:{choice}"
        if template is not None:
            meta["explanation_id"] = f"{time.strftime('%Y-%m-%d')}.{db.nid('trj')}"
            if user.consent_training:
                meta["_xai"] = {
                    "model": choice,
                    "system": system,
                    "template": template,
                    "fields": fields,
                    "target": out["hint"],
                }
        return out["hint"], meta
    if out.get("status") == "insufficient_evidence":
        meta.update(served_by=f"m2:{choice}", fallback_reason="insufficient_evidence_shown")
        return (
            "Mình chưa đủ bằng chứng để đưa gợi ý chắc chắn ở mức này. Bạn thử chạy code trên test tự tạo hoặc nộp bài, rồi xin gợi ý lại nhé.",
            meta,
        )
    meta["fallback_reason"] = "m2_error"
    return None, meta


def source(meta):
    served_by = meta["served_by"]
    return {
        **({"explanation_id": meta["explanation_id"]} if meta.get("explanation_id") else {}),
        **({"approach_stage": meta["approach_stage"]} if "approach_stage" in meta else {}),
        "served_by": served_by,
        "label": "M3 và trợ lý chung"
        if served_by == "m2+agent"
        else CHOICES.get(served_by.removeprefix("m2:"), {}).get("label", "Trợ lý chung"),
        "latency_s": meta["latency_s"],
        "fallback_reason": meta["fallback_reason"],
    }


def answer(
    user,
    problem,
    code,
    language,
    level,
    mode,
    emit,
    fallback,
    *,
    submission=None,
    grounded=False,
    record=True,
):
    """Share source reporting and the fallback path across requested and automatic hints."""
    auto = submission is not None
    t0 = time.monotonic()
    text, meta = None, {"served_by": "fallback:agent", "fallback_reason": None, "latency_s": 0}
    try:
        if auto:
            text, meta = generate(user, problem, code, language, level, emit, submission=submission)
        else:
            text, meta = generate(user, problem, code, language, level, emit)
        if grounded and (text is None or meta["fallback_reason"] == "insufficient_evidence_shown"):
            if meta["fallback_reason"] == "m2_not_ready":
                emit("hint_status", {"m3_loading": True})
            text = None
            return None, meta
        if text is None:
            if meta["fallback_reason"] == "m2_not_ready":
                emit("hint_status", {"m3_loading": True})
            if meta["fallback_reason"]:
                emit("tool", {"name": "hint_fallback", "status": "finished", "summary": "dùng trợ lý chung"})
            text = fallback()
            meta["latency_s"] = round(time.monotonic() - t0, 1)
        emit("hint_source", source(meta))
        return text, meta
    finally:
        if record:
            trajectory(user, problem, mode, level, meta, text, submission=submission)


def trajectory(user, problem, mode, level, meta, text, *, submission=None, kind=None, exclude_from_ope=False):
    from . import agent

    auto = submission is not None
    snapshot = meta.pop("_xai", None)
    explanation_id = meta.get("explanation_id")
    day, record_id = (
        explanation_id.split(".") if explanation_id else (time.strftime("%Y-%m-%d"), db.nid("trj"))
    )
    record = {
        "schema": "traj/v1",
        "id": record_id,
        "source": "prod",
        "created_at": time.time(),
        "task": {
            "kind": kind or ("hint_m2_auto" if auto else "hint_m2"),
            "problem": problem.slug,
            "mode": mode,
            "hint_level": level,
        },
        "request_origin": "system_auto_after_submit" if auto else "student_requested",
        "user": {"anon_id": user.anon_id, "consent_training": user.consent_training},
        "meta": meta,
        "final": {"text": text},
    }
    if snapshot and user.consent_training:
        record["xai"] = snapshot
    if auto or exclude_from_ope:
        record["exclude_from_ope"] = True
    if auto:
        record["submission_id"] = submission.id
    try:
        with open(agent.TRAJ / f"{day}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        logging.getLogger(__name__).exception("hint trajectory")
