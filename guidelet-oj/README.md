# Guidelet OJ

Online judge tiếng Việt cho người học giải thuật, có trợ lý AI (Guidelet AI), tạo đề trong chat,
RAG, cấp độ người học (RL-1) và model sinh gợi ý M2. Đang chạy tại https://oj.ktoxz.id.vn.
Báo cáo hệ thống: `BAO-CAO-HE-THONG.html`.

## Thành phần

| Thư mục | Nội dung |
|---|---|
| `api/oj/` | FastAPI: auth, đề, chấm (worker gọi testgen), agent (`agent.py`, `home_agent.py`), RAG client, cấp độ người học (`learner.py`), log PolicyService (`policy_log.py`), sinh hint M2 (`hint.py`, prompt `prompts/m2-pilot-v1`), quản trị (`admin.py`) |
| `web/` | React + Vite (trang chủ chat, bài tập, làm bài 4 khung, quản trị) |
| `rag/server.py` | Service embedding Qwen3-Embedding-0.6B + rerank Qwen3-Reranker-0.6B (top-5) |
| `brand/` | Logo, favicon, ảnh chia sẻ (`make.py` sinh lại `out/`) |
| `seed/` | Dựng kho đề từ open-r1/codeforces và dịch bằng gemma4 |
| `bin/guidelet-oj` | `admin list|promote|demote|create`, `rag-sync` |
| `deploy/gpu3/` | unit systemd --user trên gpu3: `guidelet-oj` (:8100), `guidelet-rag` (:8120), `guidelet-tunnel` (Cloudflare) |
| `deploy/a6000/` | model hint M2 trên A6000 (vLLM), bộ điều khiển `ctl.py` (:8103) và đường hầm ngược sang gpu3 |

## Phụ thuộc ngoài
- testgen-api (HYB-Base) :8010 — máy chấm và sinh test; codegen-service :8090; Ollama `gemma4:31b-cloud` :11434.
- Khoá máy chấm đọc lúc chạy từ `.env` của codegen/KtoxzJudge (không nằm trong repo).
- Model M2: `guidelet/m2-hint-sealion-27b-qlora`, `guidelet/m2-hint-gemma4-e4b-lora`; mô hình người học: `guidelet/guidelet-experiments` (RL-1 GĐ5).

## Chạy
```bash
uv venv .venv && uv pip install fastapi==0.115.5 "uvicorn[standard]==0.32.1" sqlalchemy==2.0.36
cd web && npm install && npx vite build
cd ../api && OJ_HOME=.. ../.venv/bin/python -m uvicorn oj.main:app --host 127.0.0.1 --port 8100
```


Sau khi chấm, trang kết quả hiện ước lượng PFA và gợi ý tự động mức 1 cho bài WA, TLE, MLE hoặc RE. Gợi ý tự động có hàng đợi riêng, giới hạn 20 lượt mỗi người mỗi giờ và có thể ẩn trong trình duyệt. Quản trị có thể tắt ở mục model sinh gợi ý hoặc đặt `OJ_AUTO_FEEDBACK=0` trong cấu hình môi trường. Người học thấy nguồn trả lời dưới gợi ý. Quản trị xem thống kê nguồn từ trajectory trong 7 ngày.
