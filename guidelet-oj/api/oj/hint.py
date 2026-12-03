"""Sinh gợi ý bằng model M2 (guidelet-experiments, prompt m2-pilot-v1), có chọn model trong Quản trị.

Quy trình giống lúc đánh giá M2: (1) chạy code trên ví dụ để có bằng chứng đã kiểm chứng,
(2) gemma4 chẩn đoán lỗi (diagnose prompt, không đưa cách sửa), (3) model hint được chọn viết gợi ý mức L1–L4.
Model M2 chạy trên A6000 (vLLM + LoRA), gpu3 gọi qua đường hầm SSH 127.0.0.1:8111/8112; điều khiển nạp model qua :8113.
"""
import json, re, time, urllib.request
from pathlib import Path
from .config import OLLAMA_URL, MODEL
from . import db, judge

PROMPTS = Path(__file__).parent / "prompts" / "m2-pilot-v1"
CTL = "http://127.0.0.1:8113"
CHOICES = {
    "gemma4-cloud": {"label": "gemma4:31b-cloud (trợ lý chung)", "kind": "agent"},
    "m2-hint-sealion-27b": {"label": "M2 SEA-LION 27B + QLoRA (A6000)", "kind": "m2", "url": "http://127.0.0.1:8112", "hf": "guidelet/m2-hint-sealion-27b-qlora"},
    "m2-hint-gemma4-e4b": {"label": "M2 Gemma 4 E4B + LoRA (A6000)", "kind": "m2", "url": "http://127.0.0.1:8111", "hf": "guidelet/m2-hint-gemma4-e4b-lora"},
}
LANG = {"cpp17": "C++", "cpp20": "C++", "c": "C", "python3": "Python 3", "java": "Java"}


def current(): return db.get_setting("hint_model", "gemma4-cloud")


from .config import DATA
SWITCH_LOG = DATA / "hint-switch.log"      # log chuyển model, xem trên gpu3: tail -f ~/guidelet-oj/data/hint-switch.log


def glog(msg, host="gpu3", ts=None, level="info"):
    with open(SWITCH_LOG, "a") as f:
        f.write(f"{ts or time.strftime('%Y-%m-%d %H:%M:%S')} [{host}] {level.upper():5} {msg}\n")


def sync_log():
    """Kéo log của bộ điều khiển A6000 về file trên gpu3 (theo số thứ tự, không ghi trùng)."""
    try:
        after = int(db.get_setting("hint_ctl_seq", "0"))
        rows = ctl(f"/log?after={after}")
        if rows and rows[0]["seq"] > after + 1 and after: glog(f"(bỏ lỡ {rows[0]['seq'] - after - 1} dòng: bộ điều khiển A6000 đã khởi động lại)", "gpu3")
        for e in rows: glog(e["msg"], "a6000", e["ts"], e.get("level", "info"))
        if rows: db.set_setting("hint_ctl_seq", str(rows[-1]["seq"]))
        elif after and not rows:
            pass
    except Exception as e:
        pass


def log_tail(n=14):
    try: return SWITCH_LOG.read_text().splitlines()[-n:]
    except FileNotFoundError: return []


def start_log_sync():
    import threading
    def loop():
        while True:
            sync_log(); time.sleep(10)
    threading.Thread(target=loop, daemon=True, name="hint-log-sync").start()


def ctl(path, body=None, timeout=8):
    req = urllib.request.Request(CTL + path, data=json.dumps(body).encode() if body is not None else None, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r: return json.load(r)


def status():
    sync_log()
    try: remote = ctl("/status")
    except Exception as e: remote = {"error": f"không kết nối được A6000: {str(e)[:80]}"}
    return {"current": current(), "choices": [{"id": k, **{x: y for x, y in v.items() if x != "url"},
            "ready": True if v["kind"] == "agent" else bool(isinstance(remote, dict) and remote.get(k, {}).get("ready")),
            "loading": v["kind"] == "m2" and isinstance(remote, dict) and remote.get(k, {}).get("unit") in ("active", "activating") and not remote.get(k, {}).get("ready")}
            for k, v in CHOICES.items()], "a6000": remote, "log": log_tail()}


def select(model, actor="?"):
    if model not in CHOICES: raise ValueError("model không hợp lệ")
    old = current(); db.set_setting("hint_model", model)
    glog(f"{actor} chọn model sinh gợi ý: {old} -> {model}")
    target = model if CHOICES[model]["kind"] == "m2" else "none"
    glog(f"gửi lệnh tới A6000: activate {target}")
    try: ctl("/activate", {"model": target}, timeout=20)
    except Exception as e:
        glog(f"không gửi được lệnh tới A6000: {str(e)[:120]}", level="error"); raise
    time.sleep(1)
    return status()


def fill(name, **kw):
    t = (PROMPTS / name).read_text()
    for k, v in kw.items(): t = t.replace("{{" + k + "}}", v)
    return t


def chat(url, model, messages, temperature=0.2, max_tokens=2048, timeout=240, extra=None):
    body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens, **(extra or {})}
    req = urllib.request.Request(url + "/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r: return json.load(r)["choices"][0]["message"]["content"] or ""


def last_json(text):
    for m in reversed(list(re.finditer(r"\{[^{}]*(\{[^{}]*\}[^{}]*)*\}", text, re.S))):
        try: return json.loads(m.group(0))
        except Exception: continue
    return None


def evidence(user_id, p, code, language):
    lines, verdict = [], None
    try:
        r = judge.evaluate(language, code, [(str(i), s["input"], s["output"]) for i, s in enumerate(p.samples)], p.time_limit_ms, p.memory_limit_mb)
        if r.get("compileError"):
            verdict = "CE"; lines.append("Compilation error:\n" + r["compileError"][:1500])
        for x in r.get("results", []):
            i = int(x["id"])
            if x["verdict"] != "AC":
                verdict = verdict or x["verdict"]
                lines.append(f"[E{i + 1}] sample {i + 1}: verdict {x['verdict']}\ninput:\n{p.samples[i]['input'][:600]}\nexpected:\n{p.samples[i]['output'][:300]}\nactual:\n{(x.get('stdout') or '')[:300]}")
            else:
                lines.append(f"[E{i + 1}] sample {i + 1}: AC")
    except Exception as e:
        lines.append(f"(không chạy được ví dụ: {str(e)[:100]})")
    with db.SessionLocal() as s:
        sub = s.query(db.Submission).filter_by(user_id=user_id, problem_id=p.id).order_by(db.Submission.created_at.desc()).first()
        if sub and sub.verdict:
            bad = next((t for t in sub.results if t["verdict"] != "AC"), None)
            lines.append(f"[S] latest submission: {sub.verdict}, passed {sub.passed}/{sub.total} tests" + (f", first failing hidden test #{bad['test']}" if bad else ""))
            verdict = verdict or (sub.verdict if sub.verdict != "AC" else None)
    return verdict, "\n\n".join(lines) or "null"


def generate(user, p, code, language, level, emit):
    """Trả (hint_text, meta). level: 1..4."""
    choice = current(); cfg = CHOICES[choice]
    st = (p.statement or {}).get("en") or (p.statement or {}).get("vi") or {}
    prob = f"{p.title_en or p.title_vi}\n\n{st.get('legend','')}\n\nInput\n{st.get('input','')}\n\nOutput\n{st.get('output','')}\n\n" + \
           "\n".join(f"Sample {i+1} input:\n{s['input']}\nSample {i+1} output:\n{s['output']}" for i, s in enumerate(p.samples[:3])) + \
           f"\n\nTime limit {p.time_limit_ms} ms, memory limit {p.memory_limit_mb} MB."
    numbered = "\n".join(f"{i:>3}| {l}" for i, l in enumerate(code.splitlines(), 1))
    lang = LANG.get(language, language); t0 = time.time()
    emit("tool", {"name": "hint_evidence", "status": "started"})
    verdict, ev = evidence(user.id, p, code, language)
    emit("tool", {"name": "hint_evidence", "status": "finished", "summary": verdict or "không thấy lỗi ở ví dụ"})
    emit("tool", {"name": "hint_diagnose", "status": "started"})
    try:
        d_txt = chat(OLLAMA_URL, MODEL, [{"role": "system", "content": fill("diagnose_system.txt", language=lang)},
                                         {"role": "user", "content": fill("diagnose_user.txt", problem_statement_including_constraints_and_samples=prob,
                                                                          numbered_student_code=numbered, verdict_or_null=verdict or "null", evidence_or_null=ev)}],
                     temperature=0.2, max_tokens=1024)
        diag = last_json(d_txt) or {"status": "uncertain"}
    except Exception as e:
        diag = {"status": "uncertain", "error": str(e)[:100]}
    emit("tool", {"name": "hint_diagnose", "status": "finished", "summary": diag.get("status", "?")})
    target = f"{diag.get('issue_id', 'unknown')}: {diag.get('relevant_region', '')}".strip()
    lv = f"L{max(1, min(4, level))}"
    url, model = (cfg["url"], choice) if cfg["kind"] == "m2" else (OLLAMA_URL, MODEL)
    emit("tool", {"name": "hint_generate", "status": "started", "model": choice})
    meta = {"hint_model": choice, "hf": cfg.get("hf"), "level": lv, "diagnosis": diag, "verdict": verdict, "prompt_version": "m2-pilot-v1"}
    try:
        h_txt = chat(url, model, [{"role": "system", "content": fill("hint_system.txt", language=lang)},
                                  {"role": "user", "content": fill("hint_user.txt", problem_statement_including_constraints_and_samples=prob, numbered_student_code=numbered,
                                                                   verdict_or_null=verdict or "null", evidence_or_null=ev,
                                                                   issue_id_and_relevant_region_without_a_repair=target,
                                                                   validated_diagnostic_record=json.dumps(diag, ensure_ascii=False), level=lv)}],
                     extra={"chat_template_kwargs": {"enable_thinking": False}} if cfg["kind"] == "m2" else None)
        out = last_json(h_txt) or {}
    except Exception as e:
        emit("tool", {"name": "hint_generate", "status": "finished", "summary": "lỗi: " + str(e)[:80]}); meta["error"] = str(e)[:200]
        return None, meta
    meta["raw_status"] = out.get("status"); meta["latency_s"] = round(time.time() - t0, 1)
    emit("tool", {"name": "hint_generate", "status": "finished", "summary": f"{CHOICES[choice]['label'].split(' (')[0]} · {meta['latency_s']} s"})
    if out.get("status") == "ok" and out.get("hint"):
        return out["hint"], meta
    return ("Mình chưa đủ bằng chứng để đưa gợi ý chắc chắn ở mức này. Bạn thử chạy code trên test tự tạo hoặc nộp bài, rồi xin gợi ý lại nhé."
            if out.get("status") == "insufficient_evidence" else None), meta
