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
- Cấu hình `OJ_JUDGE_KEY` trong môi trường chạy API. Xem `.env.example` để biết các biến được hỗ trợ.
- Model M2: `guidelet/m2-hint-sealion-27b-qlora`, `guidelet/m2-hint-gemma4-e4b-lora`; mô hình người học: `guidelet/guidelet-experiments` (RL-1 GĐ5).

## Chạy

Chạy từ thư mục `guidelet-oj` sau khi đã cung cấp `OJ_JUDGE_KEY` trong môi trường.

```bash
(cd web && npm ci && npx vite build)
cd api
uv sync --locked
uv run uvicorn oj.main:app --host 127.0.0.1 --port 8100 --no-proxy-headers
```


Sau khi chấm, trang kết quả hiện ước lượng PFA và gợi ý tự động mức 1 cho bài WA, TLE, MLE hoặc RE. Gợi ý tự động có hàng đợi riêng, giới hạn 20 lượt mỗi người mỗi giờ và có thể ẩn trong trình duyệt. Quản trị có thể tắt ở mục model sinh gợi ý hoặc đặt `OJ_AUTO_FEEDBACK=0` trong cấu hình môi trường. Người học thấy nguồn trả lời dưới gợi ý. Quản trị xem thống kê nguồn từ trajectory trong 7 ngày.


## Sau khi deploy bản vá

- Trước khi khởi động lại dịch vụ, tạo `~/guidelet-oj/oj.env` với quyền `600`. Đổi khóa máy chấm và đặt khóa mới vào `OJ_JUDGE_KEY`. Danh sách biến và giá trị mẫu nằm trong `.env.example`.
- Giữ `OJ_TRUST_CF_HEADER=1` trên dịch vụ chỉ truy cập qua cloudflared. Đổi token cloudflared.
- Rà nhật ký cloudflared và uvicorn trước thời điểm vá để tìm request có `%2f`, `..` hoặc `//`.
