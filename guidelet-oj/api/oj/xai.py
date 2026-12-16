"""Group ablation of a recorded M3 hint, with a bounded rewrite of the template."""

import concurrent.futures
import json
import logging
import math
import re
import threading
import time
import unicodedata
import urllib.request
from contextlib import contextmanager

from fastapi import HTTPException

from . import db, limits
from .config import env_flag

SCORE_TIMEOUT = 20
REWRITE_TIMEOUT = 5
WARNING = "Đây là ước lượng độ nhạy của mô hình, không giải thích cách mô hình suy luận."
UNAVAILABLE = "Không khả dụng"
BUSY = "Đang bận"
TEMPLATE_OPTIONS = {"enable_thinking": False}
GROUPS = {
    "Đề bài": ("problem_en",),
    "Mã nộp": ("student_code",),
    "Ca kiểm thử và kết quả": ("observed_verdict", "verified_evidence"),
    "Cấp gợi ý": ("requested_level",),
    "Chẩn đoán": ("target_issue", "diagnostic_record"),
}
REWRITE = (
    "Viết lại các câu sau thành 2–3 câu tiếng Việt liền mạch. Giữ nguyên mọi mức độ "
    "(nhiều nhất, vừa, ít, chưa thấy ảnh hưởng), tên phần và số dòng. Không thêm ý, "
    "không giải thích nguyên nhân, không dùng: vì, do, nên, bởi, nguyên nhân, dẫn đến, "
    "gây ra, lý do. Chỉ trả về đoạn văn."
)
LEVELS = ("nhiều nhất", "vừa", "ít", "chưa thấy ảnh hưởng")
FORBIDDEN = re.compile(r"\b(vì|do|nên|bởi|nguyên nhân|dẫn đến|gây ra|lý do)\b", re.IGNORECASE)
ASCII_RUN = re.compile(r"(?<!\w)[a-z]+(?:[ \t]+[a-z]+){3,}(?!\w)", re.IGNORECASE)
ID = re.compile(r"(\d{4}-\d{2}-\d{2})\.(trj_[a-f0-9]+)")
log = logging.getLogger(__name__)
_admission = threading.Lock()
_state = threading.Lock()
_active_hints = 0
_hint_epoch = 0


def env_enabled():
    return env_flag("OJ_XAI_EXPLAIN", "0")


def enabled():
    return env_enabled() and db.get_setting("xai_explain", "1") == "1"


@contextmanager
def hint_in_progress():
    global _active_hints, _hint_epoch
    with _state:
        _active_hints += 1
        _hint_epoch += 1
    try:
        yield
    finally:
        with _state:
            _active_hints -= 1


def _yield_to_hints(epoch):
    from . import feedback

    with _state:
        if _active_hints or _hint_epoch != epoch or feedback._jobs.unfinished_tasks:
            raise HTTPException(503, BUSY)


def prompt(system, template, fields, group=None):
    if group:
        for tag in GROUPS[group]:
            template = re.sub(rf"<{tag}>.*?</{tag}>\s*", "", template, flags=re.DOTALL)
        if group == "Chẩn đoán":
            template = re.sub(
                r"Use the diagnostic record.*?If the diagnosis remains uncertain, abstain\.\s*",
                "",
                template,
                flags=re.DOTALL,
            )
    for key, value in fields.items():
        template = template.replace("{{" + key + "}}", value)
    return [{"role": "system", "content": system}, {"role": "user", "content": template}]


def _post(url, path, body, deadline, epoch):
    _yield_to_hints(epoch)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    req = urllib.request.Request(
        url + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=remaining) as response:
        return json.load(response)


def _log_probability(url, model, messages, target, deadline, epoch):
    base = {"model": model, "messages": messages, "chat_template_kwargs": TEMPLATE_OPTIONS}
    prefix = _post(url, "/tokenize", {**base, "add_generation_prompt": True}, deadline, epoch)["tokens"]
    continued = {
        **base,
        "messages": [*messages, {"role": "assistant", "content": target}],
        "add_generation_prompt": False,
        "continue_final_message": True,
    }
    tokens = _post(url, "/tokenize", continued, deadline, epoch)["tokens"]
    if tokens[: len(prefix)] != prefix or len(tokens) <= len(prefix):
        raise ValueError("assistant token boundary")
    response = _post(
        url,
        "/v1/completions",
        {"model": model, "prompt": tokens, "max_tokens": 0, "echo": True, "logprobs": 1},
        deadline,
        epoch,
    )
    values = response["choices"][0]["logprobs"]["token_logprobs"]
    if len(values) != len(tokens):
        raise ValueError("prompt log-probability count")
    result = math.fsum(values[len(prefix) :])
    if not math.isfinite(result):
        raise ValueError("non-finite log-probability")
    return result


def score(snapshot, deadline, epoch):
    from . import hint

    model = snapshot["model"]
    if hint.current() != model or hint.CHOICES.get(model, {}).get("kind") != "m2":
        raise ValueError("M3 model is not selected")
    url = hint.CHOICES[model]["url"]
    args = snapshot["system"], snapshot["template"], snapshot["fields"]

    def probability(group=None):
        return _log_probability(url, model, prompt(*args, group), snapshot["target"], deadline, epoch)

    full = probability()
    return {group: full - probability(group) for group in GROUPS}


def template_a(scores):
    top = max(scores.values())
    groups_by_level = {level: [] for level in LEVELS}
    for name, value in scores.items():
        level = (
            LEVELS[3]
            if value <= 0
            else LEVELS[0]
            if value == top
            else LEVELS[1]
            if value >= 0.25 * top
            else LEVELS[2]
        )
        groups_by_level[level].append(name)
    sentences = []
    for level, names in groups_by_level.items():
        if names:
            parts = ", ".join(names)
            sentences.append(
                f"Chưa thấy ảnh hưởng từ {parts}." if level == LEVELS[3] else f"{parts} có ảnh hưởng {level}."
            )
    return " ".join(sentences)


def _sentences(text):
    return [part.strip() for part in re.split(r"[.!?]+", text) if part.strip()]


def _mentions(sentence):
    return {group for group in GROUPS if re.search(rf"(?<!\w){re.escape(group.casefold())}(?!\w)", sentence)}


def _lines(text):
    return set(re.findall(r"\bdòng(?: mã)?\s+(\d+)\b", text))


def valid_rewrite(original, candidate):
    candidate = " ".join(unicodedata.normalize("NFC", candidate).casefold().split())
    sentences = _sentences(candidate)
    if (
        not 2 <= len(sentences) <= 3
        or len(candidate.split()) > 80
        or FORBIDDEN.search(candidate)
        or ASCII_RUN.search(candidate)
        or _lines(original.casefold()) != _lines(candidate)
        or re.search(
            r"[^a-zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ0-9 ,.?!:\-]", candidate
        )
    ):
        return False
    mentions = []
    for sentence in sentences:
        for clause in re.split(r"\s*[;:]\s*|,\s*(?=chưa thấy ảnh hưởng)", sentence):
            names = _mentions(clause)
            levels = {level for level in LEVELS if re.search(rf"\b{level}\b", clause)}
            if not names or len(levels) != 1:
                return False
            level = next(iter(levels))
            # Reject extra claims, negation, or unrecognised foreign text.
            remainder = clause
            for name in sorted(names, key=len, reverse=True):
                remainder = re.sub(rf"(?<!\w){re.escape(name.casefold())}(?!\w)", "", remainder)
            remainder = remainder.replace(level, "")
            pattern = (
                r"(?:[ ,]|\bvà\b|\bcùng\b|\bcả\b|\btừ\b|\bđối với\b)*"
                if level == LEVELS[3]
                else r"(?:[ ,]|\bvà\b|\bcùng\b|\bcả\b|\bcó\b|\bảnh hưởng\b|\bở mức\b|\bmức\b)*"
            )
            if not re.fullmatch(pattern, remainder):
                return False
            mentions.extend((name, level) for name in names)
    expected = {}
    for sentence in _sentences(original.casefold()):
        level = next(level for level in LEVELS if re.search(rf"\b{level}\b", sentence))
        expected.update(dict.fromkeys(_mentions(sentence), level))
    return all(expected.get(name) == level for name, level in mentions) and all(
        (name, level) in mentions for name, level in expected.items() if level in LEVELS[:2]
    )


def rewrite(sample):
    from . import hint

    return hint.chat(
        hint.OLLAMA_URL,
        hint.MODEL,
        [{"role": "system", "content": REWRITE}, {"role": "user", "content": sample}],
        temperature=0,
        max_tokens=600,
        timeout=REWRITE_TIMEOUT,
    )


def load(hint_id, user):
    from . import agent

    match = ID.fullmatch(hint_id)
    if not match:
        raise HTTPException(404, UNAVAILABLE)
    day, record_id = match.groups()
    try:
        with (agent.TRAJ / f"{day}.jsonl").open(encoding="utf-8") as records:
            for line in records:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if record.get("id") != record_id:
                    continue
                owner = record.get("user", {}).get("anon_id")
                if owner != user.anon_id and user.role != "ADMIN":
                    raise HTTPException(404, UNAVAILABLE)
                if owner == user.anon_id:
                    return record.get("xai") if user.consent_training else None
                with db.SessionLocal() as session:
                    if session.query(db.User.id).filter_by(anon_id=owner, consent_training=True).first():
                        return record.get("xai")
                return None
    except FileNotFoundError:
        pass
    raise HTTPException(404, UNAVAILABLE)


def explain(hint_id, user):
    if not enabled():
        raise HTTPException(404, "Tính năng đã tắt")
    snapshot = load(hint_id, user)
    if snapshot is None:
        raise HTTPException(404, UNAVAILABLE)
    if not _admission.acquire(blocking=False):
        raise HTTPException(503, BUSY)
    try:
        with _state:
            epoch = _hint_epoch
        _yield_to_hints(epoch)
        limits.hit("chat", user.id)
        start = time.monotonic()
        scored = concurrent.futures.Future()
        written = concurrent.futures.Future()

        def work():
            try:
                scores = score(snapshot, start + SCORE_TIMEOUT, epoch)
                if time.monotonic() >= start + SCORE_TIMEOUT:
                    raise TimeoutError
                _yield_to_hints(epoch)
                scored.set_result(scores)
                sample = template_a(scores)
                written.set_result(rewrite(sample))
            except Exception as exc:
                (written if scored.done() else scored).set_exception(exc)
            finally:
                _admission.release()

        threading.Thread(target=work, daemon=True, name="hint-explanation").start()
    except BaseException:
        _admission.release()
        raise
    try:
        sample = template_a(scored.result(timeout=max(0, start + SCORE_TIMEOUT - time.monotonic())))
    except HTTPException:
        raise
    except Exception as exc:
        log.info(
            "hint explanation unavailable total_s=%.3f reason=%s",
            time.monotonic() - start,
            type(exc).__name__,
        )
        raise HTTPException(503, UNAVAILABLE) from None
    scored_at = time.monotonic()
    text, kind, reason = sample, "mẫu", None
    try:
        candidate = written.result(timeout=REWRITE_TIMEOUT).strip()
        if valid_rewrite(sample, candidate):
            text, kind = candidate, "viết lại"
        else:
            reason = "invalid_rewrite"
    except Exception as exc:
        reason = type(exc).__name__
    end = time.monotonic()
    log.info(
        "hint explanation kind=%s total_s=%.3f score_s=%.3f rewrite_s=%.3f fallback=%s",
        kind,
        end - start,
        scored_at - start,
        end - scored_at,
        reason,
    )
    return {"text": f"{text} {WARNING}", "kind": kind}
