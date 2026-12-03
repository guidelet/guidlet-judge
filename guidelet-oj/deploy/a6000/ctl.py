"""Bộ điều khiển model sinh hint trên A6000 (chỉ nghe 127.0.0.1:8103; gpu3 gọi qua đường hầm SSH).

Chỉ hành động khi nhận lệnh từ gpu3:
  POST /activate {"model": ...}  -> ghi log "nhận lệnh", dừng model cũ, khởi động model mới, theo dõi tới khi sẵn sàng/lỗi
  GET  /status                   -> model nào đang nạp, đã sẵn sàng chưa
  GET  /log?after=<seq>          -> các dòng log điều khiển (gpu3 kéo về ghi ra file của nó)
VRAM A6000 chỉ đủ một model M2 mỗi lúc.
"""
import json, subprocess, threading, time, urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

MODELS = {"m2-hint-sealion-27b": ("guidelet-hint-sealion.service", 8102), "m2-hint-gemma4-e4b": ("guidelet-hint-e4b.service", 8101)}
LOG = deque(maxlen=500); SEQ = [0]; LOCK = threading.Lock(); JOB = {"id": 0}


def log(msg, level="info"):
    with LOCK:
        SEQ[0] += 1
        LOG.append({"seq": SEQ[0], "ts": time.strftime("%Y-%m-%d %H:%M:%S"), "level": level, "host": "a6000", "msg": msg})


def sc(*a): return subprocess.run(["systemctl", "--user", *a], capture_output=True, text=True)


def ready(name):
    unit, port = MODELS[name]
    try: return name in urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=3).read().decode()
    except Exception: return False


def status():
    return {n: {"unit": sc("is-active", u).stdout.strip(), "ready": ready(n), "port": p} for n, (u, p) in MODELS.items()}


def vram():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout.split(",")
        return f"{int(out[0]) / 1024:.1f}/{int(out[1]) / 1024:.0f} GB"
    except Exception: return "?"


def switch(target, job):
    t0 = time.time()
    for name, (unit, _) in MODELS.items():
        if name != target and sc("is-active", unit).stdout.strip() in ("active", "activating"):
            log(f"dừng {name} ({unit})"); sc("stop", unit); log(f"đã dừng {name}, VRAM {vram()}")
    if target == "none":
        log("không nạp model M2 nào (giải phóng GPU)"); return
    unit = MODELS[target][0]
    if ready(target):
        log(f"{target} đã sẵn sàng từ trước, không cần nạp lại"); return
    sc("reset-failed", unit); sc("start", "--no-block", unit); log(f"khởi động {target} ({unit})")
    last = ""
    while job == JOB["id"]:
        time.sleep(10)
        st = sc("is-active", unit).stdout.strip()
        if ready(target):
            log(f"{target} sẵn sàng sau {int(time.time() - t0)} s, VRAM {vram()}", "ok"); return
        if st == "failed":
            tail = sc("status", unit, "--no-pager", "-n", "3").stdout.strip().splitlines()[-1:]
            log(f"{target} khởi động lỗi: {tail[0][-160:] if tail else st}", "error"); return
        if st != last: log(f"{target}: {st}, đã {int(time.time() - t0)} s, VRAM {vram()}"); last = st
    log(f"bỏ theo dõi {target}: đã có lệnh chuyển mới")


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/status": return self._send(200, status())
        if u.path == "/log":
            after = int((parse_qs(u.query).get("after") or ["0"])[0])
            with LOCK: return self._send(200, [e for e in LOG if e["seq"] > after])
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/activate": return self._send(404, {"error": "not found"})
        try: m = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}").get("model")
        except Exception: return self._send(400, {"error": "bad json"})
        if m != "none" and m not in MODELS: return self._send(400, {"error": "unknown model"})
        log(f"nhận lệnh từ gpu3: chuyển sang {m}")
        JOB["id"] += 1
        threading.Thread(target=switch, args=(m, JOB["id"]), daemon=True).start()
        self._send(202, status())

    def log_message(self, *a): pass


log("bộ điều khiển khởi động")
ThreadingHTTPServer(("127.0.0.1", 8103), H).serve_forever()
