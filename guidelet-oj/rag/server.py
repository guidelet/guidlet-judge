"""Guidelet RAG: embedding Qwen3-Embedding-0.6B (chọn qua bake-off 03/12/2026), chỉ mục vector trong bộ nhớ, lưu xuống đĩa.
Collections: problems (đề), solutions (lời giải tham chiếu), knowledge (bài giảng cp-algorithms).
Chỉ nghe 127.0.0.1; guidelet-oj gọi vào. Lọc quyền (đề riêng tư) làm ngay trong truy vấn."""
import json, os, threading, time
from pathlib import Path
import numpy as np, torch
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

DATA = Path(os.environ.get("RAG_DATA", Path.home() / "guidelet-oj/data/rag")); DATA.mkdir(parents=True, exist_ok=True)
MODEL = os.environ.get("RAG_MODEL", "Qwen/Qwen3-Embedding-0.6B")
INSTRUCT = {
    "duplicate": "Given a competitive programming problem statement that may be translated or reworded, retrieve the original problem",
    "similar": "Given a competitive programming problem, retrieve other problems that need similar algorithmic techniques",
    "knowledge": "Given a question about algorithms, retrieve the lecture passage that answers it",
    "code": "Given a solution program, retrieve other solutions that use the same technique",
}
RERANK_MODEL = os.environ.get("RAG_RERANK_MODEL", "Qwen/Qwen3-Reranker-0.6B")
RERANK_K = int(os.environ.get("RAG_RERANK_K", "5"))          # chọn qua đánh giá 03/12: top-5, 512 token
RERANK_MAXLEN = int(os.environ.get("RAG_RERANK_MAXLEN", "512"))
app = FastAPI(title="Guidelet RAG")
reranker = None


class Qwen3Rerank:
    """Cách chấm theo model card Qwen3-Reranker: xác suất token "yes"."""
    def __init__(self, repo):
        from transformers import AutoTokenizer, AutoModelForCausalLM
        self.tok = AutoTokenizer.from_pretrained(repo, padding_side="left")
        self.m = AutoModelForCausalLM.from_pretrained(repo, torch_dtype=torch.float16).to(model.device).eval()
        self.yes = self.tok.convert_tokens_to_ids("yes"); self.no = self.tok.convert_tokens_to_ids("no")
        self.pre = self.tok.encode("<|im_start|>system\nJudge whether the Document meets the requirements based on the Query and the Instruct provided. Note that the answer can only be \"yes\" or \"no\".<|im_end|>\n<|im_start|>user\n", add_special_tokens=False)
        self.suf = self.tok.encode("<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n", add_special_tokens=False)

    @torch.no_grad()
    def score(self, query, docs, task):
        txt = [f"<Instruct>: {task}\n<Query>: {query}\n<Document>: {d}" for d in docs]
        enc = self.tok(txt, padding=False, truncation=True, max_length=RERANK_MAXLEN - len(self.pre) - len(self.suf), add_special_tokens=False)
        b = self.tok.pad({"input_ids": [self.pre + x + self.suf for x in enc["input_ids"]]}, padding=True, return_tensors="pt").to(self.m.device)
        lg = self.m(**b).logits[:, -1, :]
        return torch.stack([lg[:, self.no], lg[:, self.yes]], 1).float().log_softmax(1)[:, 1].exp().tolist()
lock = threading.Lock()
model = None
cols: dict = {}   # name -> {"keys": [...], "meta": [...], "vec": np.ndarray}


def enc(texts, instruct=None):
    p = f"Instruct: {INSTRUCT[instruct]}\nQuery: " if instruct else None
    return model.encode(texts, batch_size=16, normalize_embeddings=True, prompt=p, convert_to_numpy=True, show_progress_bar=False).astype(np.float16)


def save(name):
    c = cols[name]
    np.save(DATA / f"{name}.npy", c["vec"])
    with open(DATA / f"{name}.meta.jsonl", "w") as f:
        for k, m in zip(c["keys"], c["meta"]): f.write(json.dumps({"key": k, "meta": m}, ensure_ascii=False) + "\n")


def load(name):
    v, m = DATA / f"{name}.npy", DATA / f"{name}.meta.jsonl"
    if v.exists() and m.exists():
        rows = [json.loads(l) for l in open(m)]
        cols[name] = {"keys": [r["key"] for r in rows], "meta": [r["meta"] for r in rows], "vec": np.load(v)}
    else:
        cols[name] = {"keys": [], "meta": [], "vec": np.zeros((0, 1024), np.float16)}


@app.on_event("startup")
def startup():
    global model
    model = SentenceTransformer(MODEL, device="cuda" if torch.cuda.is_available() else "cpu", model_kwargs={"torch_dtype": torch.float16})
    model.max_seq_length = 1024
    for n in ("problems", "solutions", "knowledge"): load(n)
    global reranker
    if os.environ.get("RAG_RERANK", "1") == "1":
        reranker = Qwen3Rerank(RERANK_MODEL)


class Item(BaseModel):
    key: str
    text: str = Field(max_length=200_000)
    meta: dict = {}


class Upsert(BaseModel):
    collection: str = Field(pattern="^(problems|solutions|knowledge)$")
    items: list[Item]
    replace_all: bool = False


@app.post("/upsert")
def upsert(r: Upsert):
    vec = enc([i.text for i in r.items]) if r.items else np.zeros((0, 1024), np.float16)
    with lock:
        c = cols[r.collection]
        if r.replace_all:
            c.update(keys=[i.key for i in r.items], meta=[i.meta for i in r.items], vec=vec)
        else:
            pos = {k: j for j, k in enumerate(c["keys"])}
            add_k, add_m, add_v = [], [], []
            for i, v in zip(r.items, vec):
                if i.key in pos: c["meta"][pos[i.key]] = i.meta; c["vec"][pos[i.key]] = v
                else: add_k.append(i.key); add_m.append(i.meta); add_v.append(v)
            if add_k:
                c["keys"] += add_k; c["meta"] += add_m; c["vec"] = np.vstack([c["vec"], np.array(add_v)]) if len(c["vec"]) else np.array(add_v)
        save(r.collection)
    return {"count": len(cols[r.collection]["keys"])}


class Search(BaseModel):
    collection: str = Field(pattern="^(problems|solutions|knowledge)$")
    query: str = Field(max_length=60_000)
    instruct: str = Field(default="knowledge", pattern="^(duplicate|similar|knowledge|code)$")
    k: int = Field(default=8, ge=1, le=50)
    user_id: str | None = None          # để thấy đề riêng tư của chính mình
    exclude: list[str] = []
    min_rating: int | None = None
    max_rating: int | None = None
    rerank: bool = False            # chỉ dùng cho câu hỏi kiến thức


@app.post("/search")
def search(r: Search):
    q = enc([r.query], r.instruct)[0].astype(np.float32)
    with lock:
        c = cols[r.collection]
        if not c["keys"]: return {"results": []}
        s = c["vec"].astype(np.float32) @ q
        order = np.argsort(-s)
        out = []
        for j in order:
            m = c["meta"][j]; key = c["keys"][j]
            if key in r.exclude: continue
            vis = m.get("visibility", "public")
            if vis == "hidden" or (vis == "private" and m.get("owner_id") != r.user_id): continue
            rt = m.get("rating")
            if r.min_rating and (rt or 0) < r.min_rating: continue
            if r.max_rating and (rt or 99999) > r.max_rating: continue
            out.append({"key": key, "score": round(float(s[j]), 4), "meta": m})
            if len(out) >= max(r.k, RERANK_K if (r.rerank and reranker) else 0): break
    if r.rerank and reranker and out:
        head, tail = out[:RERANK_K], out[RERANK_K:]
        texts = [c["meta"].get("_text") or c["meta"].get("text", "") for c in head]
        if all(texts):
            rs = reranker.score(r.query, texts, INSTRUCT[r.instruct])
            for c, v in zip(head, rs): c["rerank"] = round(v, 4)
            head.sort(key=lambda c: -c["rerank"])
            out = head + tail
    for c in out: c["meta"] = {k: v for k, v in c["meta"].items() if k != "_text"}
    return {"results": out[:r.k]}


@app.post("/delete")
def delete(collection: str, key: str):
    with lock:
        c = cols[collection]
        if key in c["keys"]:
            j = c["keys"].index(key); c["keys"].pop(j); c["meta"].pop(j); c["vec"] = np.delete(c["vec"], j, axis=0); save(collection)
    return {"ok": True}


@app.get("/health")
def health():
    return {"ok": model is not None, "model": MODEL, "reranker": RERANK_MODEL if reranker else None, "rerank_k": RERANK_K,
            "collections": {n: len(c["keys"]) for n, c in cols.items()},
            "device": str(model.device) if model else None}
