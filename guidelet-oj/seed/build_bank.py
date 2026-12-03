"""Dựng kho đề ban đầu cho algo-oj từ open-r1/codeforces (CC-BY-4.0).
Chỉ lấy đề stdin/stdout, không tương tác, không checker riêng, test chính thức đầy đủ, có lời giải C++ AC
tham chiếu (references.jsonl của codegen). Dịch đề sang tiếng Việt bằng gemma4 (Ollama gpu3).
Ra: bank.jsonl (mỗi dòng một đề, gồm test và lời giải tham chiếu)."""
import json, os, random, re, sys, collections, concurrent.futures as cf
import pyarrow.parquet as pq, requests
from huggingface_hub import HfFileSystem

OUT = sys.argv[1] if len(sys.argv) > 1 else "bank.jsonl"
N = int(os.environ.get("BANK_N", "240"))
REFS = os.path.expanduser("~/guidelet-data/exports/2026-11-19/references.jsonl")
random.seed(42)
fs = HfFileSystem()

refs = {}
for line in open(REFS):
    d = json.loads(line)
    pid = d["problem_id"]
    m = re.fullmatch(r"codeforces-(\d+)([A-Z]\d*)", pid)
    if m: pid = f"{m.group(1)}/{m.group(2)}"
    if d["language"] == "CPP" and pid not in refs and len(d["code"]) < 12000:
        refs[pid] = d["code"]
print("refs", len(refs), flush=True)

cols = ["id", "contest_id", "index", "title", "description", "input_format", "output_format", "note", "examples",
        "rating", "tags", "time_limit", "memory_limit", "official_tests", "official_tests_complete", "input_mode",
        "interaction_format", "generated_checker"]
files = [f for f in fs.ls("datasets/open-r1/codeforces/data", detail=False) if f.endswith(".parquet")]
cand = []
for p in files:
    with fs.open(p, block_size=16 << 20) as fh:
        pf = pq.ParquetFile(fh)
        meta = pf.read(columns=["id", "rating", "official_tests_complete", "input_mode", "interaction_format", "generated_checker"]).to_pylist()
        want = [i for i, r in enumerate(meta)
                if r["input_mode"] == "stdio" and not r["interaction_format"]
                and not r["generated_checker"] and r["rating"] and 800 <= r["rating"] <= 2000 and r["id"] in refs]
        if not want: continue
        t = pf.read(columns=cols)
        for i in want:
            r = {c: t.column(c)[i].as_py() for c in cols}
            tests = r["official_tests"] or []
            size = sum(len(x["input"]) + len(x["output"]) for x in tests)
            if (5 if not r["official_tests_complete"] else 3) <= len(tests) <= 80 and size < 10_000_000:
                cand.append(r)
    print(p, len(cand), flush=True)

by = collections.defaultdict(list)
for r in cand: by[(r["rating"] // 200) * 200].append(r)
pick = []
for b in sorted(by):
    random.shuffle(by[b]); pick += by[b][: max(1, N * len(by[b]) // len(cand))]
pick = pick[:N]
print("picked", len(pick), collections.Counter((r["rating"] // 200) * 200 for r in pick), flush=True)

fix = lambda s: re.sub(r"\${3}(.+?)\${3}", r"$\1$", s or "", flags=re.S)
schema = {"type": "object", "properties": {k: {"type": "string"} for k in ("title", "legend", "input", "output", "note")},
          "required": ["title", "legend", "input", "output", "note"]}
P = ("Dịch đề lập trình thi đấu sau sang tiếng Việt chuẩn, tự nhiên, dùng thuật ngữ quen thuộc của học sinh Việt Nam "
     "(dãy, xâu, đồ thị, truy vấn, test, ...). Giữ NGUYÊN mọi công thức trong $...$, tên biến, số và định dạng Markdown. "
     "Không thêm, không bớt ý. Trả JSON với các khoá title, legend, input, output, note (note có thể rỗng).\n\n")

def tr(r):
    src = {"title": r["title"], "legend": fix(r["description"]), "input": fix(r["input_format"]),
           "output": fix(r["output_format"]), "note": fix(r["note"])}
    for _ in range(3):
        try:
            body = {"model": "gemma4:31b-cloud", "stream": False, "format": schema, "options": {"temperature": 0.2},
                    "messages": [{"role": "user", "content": P + json.dumps(src, ensure_ascii=False)}]}
            j = json.loads(requests.post("http://127.0.0.1:11434/api/chat", json=body, timeout=300).json()["message"]["content"])
            if all(j.get(k) is not None for k in ("title", "legend", "input", "output")): return src, j
        except Exception as e:
            err = e
    return src, None

out = open(OUT, "w")
with cf.ThreadPoolExecutor(6) as ex:
    for k, (r, (en, vi)) in enumerate(zip(pick, ex.map(tr, pick))):
        rec = {"slug": f"CF{r['contest_id']}{r['index']}", "source": f"Codeforces {r['contest_id']}{r['index']}",
               "source_url": f"https://codeforces.com/problemset/problem/{r['contest_id']}/{r['index']}",
               "license": "CC-BY-4.0 (open-r1/codeforces)", "tests_complete": bool(r["official_tests_complete"]), "rating": r["rating"], "tags": r["tags"] or [],
               "time_limit_ms": int((r["time_limit"] or 1) * 1000), "memory_limit_mb": int(r["memory_limit"] or 256),
               "en": en, "vi": vi, "samples": [{"input": x["input"], "output": x["output"]} for x in (r["examples"] or [])],
               "tests": [{"input": x["input"], "output": x["output"]} for x in r["official_tests"]],
               "reference": {"language": "cpp17", "source": refs[r["id"]]}}
        out.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if k % 20 == 0: print("written", k, flush=True)
print("done", flush=True)
