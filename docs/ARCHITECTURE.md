# Kiến trúc KtoxzJudge

## Sơ đồ tầng

```
                 ┌──────────────── web (Next.js) ────────────────┐
                 │  app/, features/, shared/api/client.ts         │
                 └───────────────┬────────────────────────────────┘
                                 │ HTTP /api/v1/*  (cookie phiên + CSRF)
┌────────────────────────────── backend/ktoxz ──────────────────────────────┐
│ routers/        HTTP: kiểm request (Pydantic), gọi service, trả JSON       │
│     │                                                                      │
│ services/       use case: auth, run_service, run_events, thread_titler,    │
│     │           agent_tools, worker                                        │
│     ▼                                                                      │
│ ports.py        Protocol: JudgeGateway, TestgenGateway, ChatModel,         │
│     ▲           AgentRuntime, Clock                                        │
│     │                                                                      │
│ adapters/       database (SQLAlchemy), testgen_judge + testgen_http        │
│                 (httpx), ollama + openai_chat (httpx), llm_registry        │
│                 (Strategy + Registry), octop_harness (octop SDK), clock    │
│                                                                            │
│ domain/         logic thuần: judging, lifecycle, titles, text_budget, scope │
│ container.py    composition root, dựng adapter rồi truyền vào service       │
└────────────────────────────────────────────────────────────────────────────┘
        │ HTTP                     │ HTTP                     │ SQL
  TestcaseGenerator         Ollama / vLLM (OpenAI)          Postgres
```

Hai tiến trình dùng chung code:

- **API** (`ktoxz.main:app`): `create_app()` dựng `AppContainer` và gắn vào `app.state.container`.
  Router lấy phụ thuộc qua `Depends(get_container)` và `Depends(get_db)` (`deps.py`).
- **Judge worker** (`ktoxz.services.worker`): `main()` dựng `WorkerContainer` rồi chạy `JudgeWorker`.

## Chiều phụ thuộc

`routers → services → ports ← adapters`, và mọi tầng đều được dùng `domain`.

- `domain/` không import FastAPI, SQLAlchemy, httpx hay SDK nào.
  Ngoại lệ duy nhất là `logging_setup` để log.
- Chỉ `adapters/` gọi SDK bên ngoài: httpx, octop_harness, SQLAlchemy engine.
  Service và router dùng `AsyncSession` qua `Database`. Truy vấn ORM nằm ở service và router
  vì repo chưa có tầng repository (xem `docs/CONVENTIONS.md`, mục Ngoại lệ).
- Không có singleton toàn cục. Mọi client, engine và executor đều được tạo trong `container.py`
  và truyền vào qua tham số khởi tạo.
- Lỗi: adapter đổi lỗi của thư viện thành lớp con của `KtoxzError` (`errors.py`).
  Router trả lỗi qua `ApiError`, có mã và thông báo.

## Các luồng chính

**Chấm bài.** `POST /api/v1/submissions` tạo submission và `judge_jobs` với trạng thái `QUEUED`.
Worker chạy `JudgeWorker.run_once()` (Template Method `JobLifecycle`) qua các bước:

1. `claim`: nhận job bằng lease 30 giây (`FOR UPDATE SKIP LOCKED`).
2. `execute`: gửi bài sang `JudgeGateway.evaluate`, tính điểm bằng `domain.judging.score_submission`,
   rồi ghi kết quả. Heartbeat gia hạn lease 5 giây một lần.
3. `on_failure`: chuyển submission sang `IE` và job sang `FAILED`.

**Trợ lý AI.** `POST /threads/{id}/messages` tạo message và run, rồi gọi `RunExecutor.launch`.
`AssistantRun` (cũng là `JobLifecycle`) qua các bước:

1. `claim`: chuyển run sang trạng thái running.
2. `execute`: stream từ `AgentRuntime`. Mỗi sự kiện được ghi vào `run_events` trước khi client
   thấy.
3. `on_success`: chốt run ở completed, cancelled hoặc failed, rồi đặt tiêu đề nền.

SSE (`GET /runs/{id}/events`) đọc lại `run_events` và hỗ trợ `Last-Event-ID`.
Tool của agent lấy phạm vi quyền từ `current_scope` (ContextVar), không lấy từ đối số model đưa vào.

## Điểm mở rộng

| Muốn thêm | Làm ở đâu |
|---|---|
| Tool cho trợ lý | Thêm hàm `@tool` trong `services/agent_tools.build_tools` và đưa vào danh sách trả về. Tool chỉ đọc, lọc theo `_get_scope()` |
| Dịch vụ chấm khác | Viết adapter cài `JudgeGateway` trong `adapters/` rồi nối vào `container.py` |
| Model chat khác | Viết adapter cài `ChatModel` và hàm dựng `ProviderConfig`, rồi đăng ký thêm mục mới vào `adapters/llm_registry.LLM_PROVIDERS` (Strategy + Registry, A4) |
| Job nền mới | Kế thừa `domain.lifecycle.JobLifecycle` và cài `claim`, `execute`, `on_success`, `on_failure` |
| Cấu hình mới | Thêm trường vào `config.Settings` (biến `KTOXZ_*`) và mô tả trong `.env.example` |
