"""Dịch các đề chưa có bản tiếng Việt trong CSDL algo-oj bằng gemma4 (Ollama). Chạy lại được."""
import json, re, sys, concurrent.futures as cf, urllib.request
sys.path.insert(0, sys.argv[1])
from oj import db
P = ("Dịch đề lập trình thi đấu sau sang tiếng Việt chuẩn, tự nhiên, dùng thuật ngữ quen thuộc của học sinh Việt Nam "
     "(dãy, xâu, đồ thị, truy vấn, test, ...). Giữ NGUYÊN mọi công thức trong $...$, tên biến, số và định dạng Markdown. "
     "Không thêm, không bớt ý. Chỉ trả về một đối tượng JSON với các khoá title, legend, input, output, note (note có thể rỗng).\n\n")

def tr(pid, en):
    for _ in range(3):
        try:
            body = {"model": "gemma4:31b-cloud", "stream": False, "options": {"temperature": 0.2},
                    "messages": [{"role": "user", "content": P + json.dumps(en, ensure_ascii=False)}]}
            req = urllib.request.Request("http://127.0.0.1:11434/api/chat", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            txt = json.load(urllib.request.urlopen(req, timeout=300))["message"]["content"]
            m = re.search(r"\{.*\}", txt, re.S); raw = m.group(0)
            try: j = json.loads(raw)
            except json.JSONDecodeError: j = json.loads(re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", raw))
            if j.get("title") and j.get("legend"): return pid, j
        except Exception as e:
            print("retry", pid, str(e)[:100], flush=True)
    return pid, None

with db.SessionLocal() as s:
    todo = [(p.id, {"title": p.title_en, **(p.statement.get("en") or {})}) for p in s.query(db.Problem).filter_by(source_kind="bank") if not (p.statement or {}).get("vi")]
print("todo", len(todo), flush=True)
done = 0
with cf.ThreadPoolExecutor(6) as ex:
    for pid, j in ex.map(lambda a: tr(*a), todo):
        if not j: continue
        with db.SessionLocal() as s:
            p = s.get(db.Problem, pid); st = dict(p.statement)
            st["vi"] = {k: j.get(k, "") or "" for k in ("legend", "input", "output", "note")}
            p.statement = st; p.title_vi = j["title"]; s.commit()
        done += 1
        if done % 20 == 0: print("translated", done, flush=True)
print("done", done, flush=True)
