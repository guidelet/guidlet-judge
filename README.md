# KtoxzJudge

## Mục đích repo

KtoxzJudge là nền tảng chấm bài lập trình gồm ba tiến trình:

- **Backend API** (`backend/`, FastAPI + Postgres, cổng mặc định 8084): đăng nhập, bài toán,
  testcase, submission, hàng đợi, và trợ lý AI có tool read-only.
- **Judge worker** (`python -m ktoxz.services.worker`): lấy job từ hàng đợi rồi chấm qua
  TestcaseGenerator.
- **Web** (`web/`, Next.js 15, cổng 3001).

KtoxzJudge không tự chạy code người dùng. Việc chấm luôn đi qua dịch vụ TestcaseGenerator
(`/v1/judge/languages`, `/v1/judge/evaluate`) bằng HTTP, kèm header `X-API-Key`.
Nếu dịch vụ chấm lỗi, submission nhận `IE` chứ không bị tính thành `WA` hay `AC`.
Input và output của test ẩn không xuất hiện trong API công khai.

## Cách chạy local

Cần có Python 3.12, [uv](https://docs.astral.sh/uv/), Node 22 và Docker.

```powershell
Copy-Item .env.example .env   # rồi điền đủ các biến bắt buộc
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-ktoxzjudge.ps1
```

Script này khởi động Postgres (`infra/docker-compose.yml`), backend, judge worker và web, rồi đợi
`/api/ready`. Dừng bằng tham số `-Stop`.

Nếu muốn chạy từng phần riêng:

```powershell
docker compose -f infra/docker-compose.yml --env-file .env up -d
cd backend; uv sync --locked --python 3.12
uv run uvicorn ktoxz.main:app --host 127.0.0.1 --port 8084
uv run python -m ktoxz.services.worker      # terminal khác
cd ..\web; npm ci; npm run dev                # terminal khác
```

Mọi cấu hình nằm trong biến môi trường `KTOXZ_*`. Xem mô tả từng biến ở `.env.example`.
Thiếu biến bắt buộc hoặc sai ràng buộc (ví dụ `KTOXZ_LLM_MAX_INPUT_TOKENS + KTOXZ_LLM_MAX_OUTPUT_TOKENS > KTOXZ_LLM_CONTEXT_WINDOW`) thì backend dừng ngay khi khởi động.

- **LLM trợ lý AI:** chọn qua `KTOXZ_LLM_PROVIDER` (`ollama` mặc định hoặc `openai` cho vLLM / endpoint OpenAI-compatible), kèm `KTOXZ_LLM_BASE_URL`, `KTOXZ_LLM_MODEL` và `KTOXZ_LLM_API_KEY` (tùy chọn). Khi `KTOXZ_LLM_PROVIDER=ollama`, hai biến cũ `KTOXZ_OLLAMA_BASE_URL` và `KTOXZ_CHAT_MODEL` vẫn tương thích ngược.
- **Trạng thái dịch vụ:** `/healthz` báo liveness; `/api/ready` báo trạng thái `database`, `llm` (`ready`, `provider`, `model`) và `testgen`. Khi LLM chưa sẵn sàng (ví dụ vLLM đang khởi động), trợ lý báo rõ `"Model chưa sẵn sàng"` thay vì treo.

## Cách chạy test

```powershell
docker compose -f infra/docker-compose.yml up -d   # test tích hợp dùng DB ktoxzjudge_test
cd backend
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest -q
cd ..\web; npm run typecheck
```

- `tests/domain`, `tests/adapters`, `tests/services`: test đơn vị, không cần DB, mạng hay đồng hồ thật.
- Các file `tests/test_*.py` khác: test tích hợp qua API, dùng Postgres thật và fake judge/agent.
- Test cần Ollama hoặc TestcaseGenerator thật thì gắn `@pytest.mark.integration`. Mặc định các test
  này không chạy, kể cả trong CI.

CI (`.github/workflows/ci.yml`) chạy đủ các bước trên cho mỗi PR.

## Cấu trúc và quy ước

```
backend/ktoxz/
  domain/      logic thuần: chấm điểm, vòng đời job, tiêu đề, phạm vi quyền
  ports.py     giao diện: JudgeGateway, TestgenGateway, ChatModel, AgentRuntime, Clock
  adapters/    Postgres, HTTP TestcaseGenerator, Ollama, Octop harness, đồng hồ
  services/    use case: auth, run assistant, event store/SSE, tool của agent, judge worker
  routers/     HTTP API (FastAPI)
  container.py composition root: dựng mọi phụ thuộc cho API và worker
  errors.py    cây exception KtoxzError
backend/tests/ phản chiếu cấu trúc của ktoxz/
web/           Next.js (app/, features/, shared/)
```

- Quy tắc chung của org: [docs/QUY-TAC-CODE.md](docs/QUY-TAC-CODE.md).
- Quy ước riêng và ngoại lệ của repo: [docs/CONVENTIONS.md](docs/CONVENTIONS.md).
- Kiến trúc, chiều phụ thuộc, điểm mở rộng: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
- Triển khai trên A6000: [docs/deploy-a6000.md](docs/deploy-a6000.md) và nhật ký vận hành [OPS_LOG.md](OPS_LOG.md).
- Kế hoạch refactor và các điểm chờ quyết định: [docs/REFACTOR-PLAN.md](docs/REFACTOR-PLAN.md).
- Việc còn để lại: [FOLLOWUPS.md](FOLLOWUPS.md).
