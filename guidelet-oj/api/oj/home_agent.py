"""Trợ lý ở trang chủ: hỏi đáp giải thuật, tìm bài, lộ trình, chạy code, chuyển sang tạo đề.
Cùng harness với trợ lý trong trang làm bài (policy Ollama, tool, guard, trajectory)."""

import json, re, secrets, time, urllib.parse
from sqlalchemy import func
from .config import MODEL
from . import db, judge
from .agent import _chat, _short, guard_answer, TRAJ

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": "Tra bài giảng thuật toán (cp-algorithms) để giải thích có nguồn. Trả các đoạn liên quan kèm tiêu đề và URL; khi dùng hãy trích dẫn dạng [tiêu đề](URL).",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_problems",
            "description": "Tìm đề trong kho theo từ khoá (tên, nội dung), chủ đề (thẻ Codeforces tiếng Anh như 'dp', 'two pointers', 'graphs') và khoảng độ khó. Bỏ qua đề người dùng đã AC trừ khi include_solved.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                    "min_rating": {"type": "integer"},
                    "max_rating": {"type": "integer"},
                    "include_solved": {"type": "boolean"},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_problem",
            "description": "Lấy đề bài theo mã (ví dụ CF734A, GT0001): tên, giới hạn, nội dung tóm tắt, ví dụ, độ khó.",
            "parameters": {
                "type": "object",
                "properties": {"slug": {"type": "string"}},
                "required": ["slug"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_user_progress",
            "description": "Tiến độ của người dùng: số bài đã AC theo chủ đề và độ khó, bài làm dở gần đây, độ khó cao nhất đã giải.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_code",
            "description": "Chạy một chương trình (cpp17, python3, java, c) với input cho trước, trả stdout/stderr/thời gian. Dùng để minh hoạ hoặc kiểm tra ví dụ nhỏ.",
            "parameters": {
                "type": "object",
                "properties": {
                    "language": {"type": "string", "enum": list(judge.LANGS)},
                    "source": {"type": "string"},
                    "stdin": {"type": "string"},
                },
                "required": ["language", "source"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "draft_problem",
            "description": "Ghi (hoặc cập nhật) đề nháp mà người dùng muốn tạo. Giao diện sẽ hiện thẻ đề nháp có nút Tạo đề. Chỉ gọi khi đã đủ thông tin; truyền đầy đủ mọi trường, không chỉ phần thay đổi.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["idea", "paste"],
                        "description": "idea: từ ý tưởng; paste: đề dán từ nơi khác",
                    },
                    "title": {"type": "string"},
                    "legend": {"type": "string"},
                    "input": {"type": "string"},
                    "output": {"type": "string"},
                    "note": {"type": "string"},
                    "time_limit_ms": {"type": "integer"},
                    "memory_limit_mb": {"type": "integer"},
                    "samples": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {"input": {"type": "string"}, "output": {"type": "string"}},
                            "required": ["input", "output"],
                        },
                    },
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "thẻ Codeforces tiếng Anh",
                    },
                    "estimated_rating": {"type": "integer"},
                    "missing": {"type": "array", "items": {"type": "string"}},
                    "check_language": {"type": "string", "enum": ["python3", "cpp17"]},
                    "check_source": {
                        "type": "string",
                        "description": "lời giải trâu (đơn giản, chắc đúng) để hệ thống tự kiểm output của các ví dụ",
                    },
                },
                "required": [
                    "kind",
                    "title",
                    "legend",
                    "input",
                    "output",
                    "samples",
                    "check_language",
                    "check_source",
                ],
            },
        },
    },
]

SYSTEM = """Bạn là trợ lý của Guidelet OJ, một online judge tiếng Việt cho người học giải thuật.
Bạn giúp: giải thích khái niệm và thuật toán (có ví dụ nhỏ, độ phức tạp), gợi ý bài luyện từ kho đề, lập lộ trình theo trình độ, xem và chạy thử code, hướng dẫn tạo đề.
Nguyên tắc:
- Trả lời bằng tiếng Việt, rõ ràng, ngắn gọn; công thức trong $...$; code trong khối ```.
- Khi giải thích khái niệm hoặc thuật toán, dùng search_knowledge để dựa trên bài giảng và trích dẫn nguồn ở cuối câu trả lời.
- Khi gợi ý bài, LUÔN dùng tool search_problems và chỉ nêu bài có thật trong kết quả, dạng liên kết Markdown [MÃ · Tên](/bai/MÃ) kèm độ khó.
- Khi người dùng hỏi về tiến độ, cấp độ hoặc nên học gì tiếp, gọi get_user_progress trước; ưu tiên recommended_next (đã chọn vừa sức theo mô hình người học) và nói rõ cấp độ hiện tại.
- Không khẳng định output của code khi chưa chạy run_code.
- Với đề trong kho mà người dùng đang luyện: không đưa lời giải hoàn chỉnh; gợi ý hướng đi và mời họ mở trang làm bài (/bai/MÃ) để trợ lý ở đó kiểm tra code.
- TẠO ĐỀ: người dùng có thể kể ý tưởng hoặc dán nguyên một đề từ nơi khác. Khi người dùng nhờ viết/soạn/cho một đề bài, BẮT BUỘC gọi draft_problem ngay trong lượt này:
  KHÔNG BAO GIỜ viết nguyên đề (Input/Output/Ví dụ) ra dạng văn bản. Ý tưởng mơ hồ thì tự chọn giới hạn và định dạng hợp lý, nêu rõ trong đề (không cần hỏi lại);
  chỉ hỏi lại khi thật sự không đoán được người dùng muốn bài gì. Lời nhắn kèm theo chỉ giải thích ngắn ý tưởng của bài.
  Với đề dán vào: tách các phần, dịch sang tiếng Việt, giữ nguyên công thức và ví dụ, không bịa giới hạn còn thiếu (ghi vào missing và hỏi lại).
  Khi đủ thông tin, gọi draft_problem với đề đầy đủ, 1–2 ví dụ, và check_source là một lời giải trâu ngắn (ưu tiên python3). Hệ thống chạy lời giải trâu trên ví dụ;
  nếu output ví dụ lệch, tool trả lỗi kèm output đúng: hãy sửa ví dụ (hoặc sửa lời giải trâu nếu nó sai) rồi gọi lại.
  Sau đó nhắn ngắn: mời người dùng xem thẻ đề nháp và bấm “Tạo đề này”, hoặc nói điều muốn sửa. Không tự nói là đã tạo đề.
  Khi người dùng muốn sửa, gọi lại draft_problem với bản đầy đủ đã sửa.
- Ngoài phạm vi lập trình và giải thuật: từ chối ngắn gọn, lịch sự."""


class HomeEnv:
    def __init__(self, user):
        self.u = user
        self.touched = set()
        self.draft = None

    def _status(self, s):
        m = {}
        for pid, v in s.query(db.Submission.problem_id, db.Submission.verdict).filter_by(user_id=self.u.id):
            m[pid] = "ac" if v == "AC" or m.get(pid) == "ac" else "tried"
        return m

    def search_problems(
        self, query="", tags=None, min_rating=None, max_rating=None, include_solved=False, limit=6
    ):
        from . import rag

        tags = [t.lower() for t in (tags or [])]
        with db.SessionLocal() as s:
            st = self._status(s)
            ps = {
                p.slug: p
                for p in s.query(db.Problem).filter(
                    db.Problem.visibility == "public", db.Problem.status == "ready"
                )
            }
            order = (
                [r["key"] for r in rag.search("problems", query, "similar", k=60)]
                if (query or "").strip()
                else []
            )
            order += [k for k in sorted(ps, key=lambda k: ps[k].rating or 0) if k not in order]
            out = []
            for k in order:
                p = ps.get(k)
                if not p:
                    continue
                if tags and not all(t in [x.lower() for x in p.tags] for t in tags):
                    continue
                if min_rating and (p.rating or 0) < min_rating:
                    continue
                if max_rating and (p.rating or 9999) > max_rating:
                    continue
                if not include_solved and st.get(p.id) == "ac":
                    continue
                out.append(p)
            res = [
                {
                    "slug": p.slug,
                    "title": p.title_vi or p.title_en,
                    "rating": p.rating,
                    "tags": p.tags,
                    "status": st.get(p.id),
                }
                for p in out[: limit or 6]
            ]
            return {
                "count": len(out),
                "problems": res,
                "ranked_by": "độ liên quan" if order and (query or "").strip() else "độ khó",
            }

    def get_problem(self, slug):
        with db.SessionLocal() as s:
            p = (
                s.query(db.Problem).filter_by(slug=slug.strip().upper()).first()
                or s.query(db.Problem).filter_by(slug=slug.strip()).first()
            )
            if not p or p.visibility != "public":
                return {"error": "không có đề này"}
            self.touched.add(p.slug)
            st = (p.statement or {}).get("vi") or (p.statement or {}).get("en") or {}
            return {
                "slug": p.slug,
                "title": p.title_vi or p.title_en,
                "rating": p.rating,
                "tags": p.tags,
                "time_limit_ms": p.time_limit_ms,
                "memory_limit_mb": p.memory_limit_mb,
                "legend": _short(st.get("legend"), 2500),
                "input": _short(st.get("input"), 1200),
                "output": _short(st.get("output"), 800),
                "samples": p.samples[:2],
                "link": f"/bai/{p.slug}",
            }

    def search_knowledge(self, query):
        from . import rag

        hits = rag.knowledge(query, k=4)
        if not hits:
            return {"error": "chưa tra được bài giảng"}
        return {
            "passages": [
                {"title": h["title"], "url": h["url"], "text": passage(h["key"]), "license": h["license"]}
                for h in hits
            ]
        }

    def get_user_progress(self):
        with db.SessionLocal() as s:
            st = self._status(s)
            ps = {p.id: p for p in s.query(db.Problem).filter(db.Problem.id.in_(list(st)))} if st else {}
            solved = [ps[i] for i, v in st.items() if v == "ac" and i in ps]
            tried = [ps[i] for i, v in st.items() if v == "tried" and i in ps]
            by_tag = {}
            for p in solved:
                for t in p.tags:
                    by_tag[t] = by_tag.get(t, 0) + 1
            from . import learner

            lv = learner.assess(self.u.id, k=5, log_decision=True, context="assistant")
            return {
                "level": f"{lv['level']} · {lv['level_name']}",
                "ability_theta": lv["theta"],
                "ability_sd": lv["theta_sd"],
                "level_confident": lv["confident"],
                "observations": lv["n_obs"],
                "recommended_next": [
                    {
                        "slug": c["slug"],
                        "title": c["title"],
                        "rating": c["rating"],
                        "p_ac_first_try": c["p_ac"],
                    }
                    for c in lv["recommendations"]
                ],
                "note": "Cấp độ và P(AC) từ mô hình người học PFA (RL-1); bài gợi ý nằm trong vùng vừa sức P(AC) 0,45–0,8.",
                "solved": len(solved),
                "max_rating_solved": max([p.rating or 0 for p in solved] or [0]),
                "solved_by_tag": dict(sorted(by_tag.items(), key=lambda x: -x[1])),
                "in_progress": [
                    {"slug": p.slug, "title": p.title_vi or p.title_en, "rating": p.rating} for p in tried[:8]
                ],
            }

    def run_code(self, language, source, stdin=""):
        r = judge.evaluate(language, source, [("x", stdin or "", "")], 3000, 256)
        if r.get("compileError"):
            return {"compile_error": _short(r["compileError"], 1500)}
        x = r["results"][0]
        return {
            "verdict": "OK" if x["verdict"] in ("AC", "WA") else x["verdict"],
            "stdout": _short(x.get("stdout")),
            "stderr": _short(x.get("stderr"), 500),
            "ms": x.get("elapsedMs"),
        }

    def draft_problem(self, **d):
        d = {k: v for k, v in d.items() if v is not None}
        if not d.get("samples"):
            return {"error": "cần ít nhất một ví dụ có input và output"}
        src = d.get("check_source")
        lang = d.get("check_language") or "python3"
        d = {k: v for k, v in d.items() if k not in ("check_source", "check_language")}
        if not src:
            return {"error": "cần check_source: một lời giải trâu để kiểm output của ví dụ"}
        ins = [x["input"] if x["input"].endswith("\n") else x["input"] + "\n" for x in d["samples"]]
        r = judge.evaluate(lang, src, [(str(i), x, "") for i, x in enumerate(ins)], 5000, 256)
        if r.get("compileError"):
            return {"error": "lời giải trâu lỗi biên dịch: " + _short(r["compileError"], 600)}
        bad = []
        for x in r["results"]:
            i = int(x["id"])
            got = (x.get("stdout") or "").split()
            want = d["samples"][i]["output"].split()
            if x["verdict"] not in ("AC", "WA"):
                bad.append({"sample": i + 1, "error": "lời giải trâu bị " + x["verdict"]})
            elif got != want:
                bad.append(
                    {
                        "sample": i + 1,
                        "draft_output": d["samples"][i]["output"],
                        "brute_force_output": x.get("stdout"),
                    }
                )
        if bad:
            return {
                "error": "output ví dụ không khớp lời giải trâu; kiểm tra lại rồi gọi draft_problem lần nữa",
                "mismatches": bad,
            }
        d.setdefault("time_limit_ms", 1000)
        d.setdefault("memory_limit_mb", 256)
        d.setdefault("missing", [])
        self.draft = d
        return {"ok": True, "shown_to_user": True, "missing": d["missing"]}

    def call(self, name, args):
        fn = getattr(self, name, None) if name in {t["function"]["name"] for t in TOOLS} else None
        if not fn:
            return {"error": f"không có tool {name}"}
        try:
            return fn(**args)
        except TypeError as e:
            return {"error": f"tham số sai: {e}"}
        except Exception as e:
            return {"error": str(e)[:300]}


def summ(name, o):
    if "error" in o:
        return "lỗi: " + o["error"][:100]
    if name == "search_problems":
        return f"{o['count']} đề khớp"
    if name == "search_knowledge":
        return f"{len(o['passages'])} đoạn bài giảng"
    if name == "get_problem":
        return o["slug"]
    if name == "get_user_progress":
        return f"đã giải {o['solved']} bài"
    if name == "run_code":
        return "lỗi biên dịch" if "compile_error" in o else f"{o['verdict']} · {o['ms']} ms"
    if name == "draft_problem":
        return "đã soạn đề nháp"
    return "xong"


def run(user, thread, user_msg, emit, max_steps=8):
    msgs = [{"role": "system", "content": SYSTEM + f"\nNgười dùng: {user.display_name or user.username}."}]
    if thread.draft:
        msgs.append(
            {
                "role": "system",
                "content": "Đề nháp hiện tại trong hội thoại: "
                + json.dumps(thread.draft, ensure_ascii=False)[:8000],
            }
        )
    for m in thread.messages[-12:]:
        msgs.append({"role": m["role"], "content": m["content"]})
    msgs.append({"role": "user", "content": user_msg})
    env = HomeEnv(user)
    traj = {
        "schema": "traj/v1",
        "id": "trj_" + secrets.token_hex(8),
        "created_at": time.time(),
        "source": "prod",
        "task": {"kind": "home_chat", "mode": "hoc"},
        "user": {"anon_id": user.anon_id, "consent_training": user.consent_training},
        "policy": {"name": MODEL, "version": "v0", "prompt_version": "home-p1"},
        "steps": [],
    }
    answer, t0, pre, nudged = None, time.time(), [], False
    for step in range(max_steps):
        try:
            r = _chat(msgs, TOOLS)
        except Exception as e:
            emit("error", {"message": f"Không gọi được model: {e}"})
            return None, None
        m = r["choices"][0]["message"]
        calls = m.get("tool_calls") or []
        traj["steps"].append(
            {"i": step, "usage": r.get("usage"), "content": m.get("content"), "tool_calls": calls}
        )
        if not calls:
            txt = m.get("content") or ""
            if env.draft is None and not nudged and _looks_like_statement(txt):
                nudged = True
                msgs.append({"role": "assistant", "content": txt})
                msgs.append(
                    {
                        "role": "user",
                        "content": "(hệ thống) Bạn vừa viết đề dạng văn bản. Hãy gọi draft_problem với đúng đề này (kèm ví dụ và check_source) để tạo thẻ đề nháp; sau đó chỉ nhắn 1–2 câu ngắn.",
                    }
                )
                continue
            answer = "\n\n".join(pre + [txt]).strip()
            break
        if (m.get("content") or "").strip():
            pre.append(m["content"].strip())  # lời nói kèm tool call
        msgs.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": calls})
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            emit("tool", {"name": name, "status": "started"})
            ts = time.time()
            obs = env.call(name, args)
            emit(
                "tool",
                {
                    "name": name,
                    "status": "finished",
                    "ms": int((time.time() - ts) * 1000),
                    "summary": summ(name, obs),
                },
            )
            traj["steps"][-1].setdefault("obs", []).append({"tool": name, "obs": obs})
            msgs.append(
                {
                    "role": "tool",
                    "tool_call_id": c.get("id", name),
                    "content": json.dumps(obs, ensure_ascii=False),
                }
            )
    if answer is None:
        msgs.append({"role": "user", "content": "Hết số bước cho phép. Tóm tắt ngắn những gì đã có."})
        try:
            answer = _chat(msgs, tools=False)["choices"][0]["message"].get("content") or ""
        except Exception:
            answer = "Mình chưa kịp trả lời trong giới hạn bước, bạn hỏi lại cụ thể hơn nhé."
    blocked = False
    if env.touched:  # đã đọc một đề trong kho: áp luật không đưa code lời giải dài
        answer, blocked = guard_answer(answer, "hoc", 0)
    traj["final"] = {"text": answer, "guard_blocked": blocked}
    traj["wall_ms"] = int((time.time() - t0) * 1000)
    with open(TRAJ / time.strftime("%Y-%m-%d.jsonl"), "a") as f:
        f.write(json.dumps(traj, ensure_ascii=False) + "\n")
    return answer, env.draft


def _looks_like_statement(t):
    t = t.lower()
    hits = sum(k in t for k in ("đầu vào", "input", "đầu ra", "output", "ví dụ", "giới hạn"))
    return hits >= 3 and ("đầu vào" in t or "input" in t)


def title_for(msg):
    t = re.sub(r"\s+", " ", msg).strip()
    return t[:60] + ("…" if len(t) > 60 else "")


_PASS = {}


def rag_source():
    import os
    from pathlib import Path

    return (
        Path(os.environ.get("OJ_HOME", Path.home() / "guidelet-oj")) / "data/rag/source/cpalgo_chunks.jsonl"
    )


def passage(key, n=1400):
    if not _PASS:
        for line in open(rag_source(), encoding="utf8"):
            r = json.loads(line)
            _PASS[r["chunk_id"]] = r["text"]
    t = _PASS.get(key, "")
    return t if len(t) <= n else t[:n] + "…"
