# Kế hoạch refactor KtoxzJudge (bước R-a)

Ngày lập: 11/11/2026. Căn cứ: `QUY-TAC-CODE.md` v1.0, mục 1 (repo `guidlet-judge`, Khôi quyết định phạm vi) và mục 2 (R1–R7).

Đây là danh sách đề xuất của bước **R-a**. Theo R3, chủ repo cần duyệt trước khi sang R-b.

## Trạng thái (11/11/2026, nhánh `code-standards-refactor`)

| Bước | Trạng thái |
|---|---|
| R-b: pyproject, uv.lock, CI, ruff format/check, mypy --strict | Xong |
| R-c: errors, ports/adapters, container DI, bỏ global, Template Method, tách run_service | Xong |
| R-c: test đơn vị không cần DB cho code mới | Xong |
| R-d: README, ARCHITECTURE, CONVENTIONS, .env.example | Xong |
| Các mục ở phần 3 (Alembic, `src/`, trường X1, lint web) | Chờ quyết định; đã ghi ở `docs/CONVENTIONS.md` (Ngoại lệ) và `FOLLOWUPS.md` |
| Lỗi tìm thấy khi refactor | Hai lỗi, mỗi lỗi một commit `fix` riêng kèm test tái hiện: PATCH `allowedLanguages` trả 500; tool `get_problem` không trả đề bài |

## 0. Điều kiện trước khi bắt đầu

| # | Việc | Quy tắc |
|---|---|---|
| 0.1 | Nhánh `harness_v1` đang có 15 file sửa dở (backend `harness_service.py`, nhiều file `web/`). Chốt và merge (hoặc tách) phần tính năng này trước, refactor đi nhánh riêng từ `main` | R5, G2, G5 |
| 0.2 | Repo **chưa có CI** (không có `.github/workflows`). R4 yêu cầu CI xanh mới được refactor, nên PR đầu tiên là dựng CI tối thiểu (pytest + `tsc --noEmit`) trên code hiện tại, không đổi code | R4, G6 |
| 0.3 | Dọn file không thuộc repo: `__pycache__/`, `.chrome-diagram-export/`, ảnh/xml sơ đồ trong `docs/` (quyết định giữ hay đưa ra ngoài), thêm vào `.gitignore` | S6 |
| 0.4 | Thêm `docs/QUY-TAC-CODE.md` (bản sao) và `docs/CONVENTIONS.md` (ghi công cụ cho phần TypeScript, mục "Ngoại lệ") | mục 0, mục 1 |

## 1. Hiện trạng (khảo sát)

**Backend** `backend/ktoxz/` — FastAPI + SQLAlchemy async + Postgres, ~3.900 dòng, Python 3.12.

- Cấu trúc phẳng: `routers/` (8 file), `services/` (9 file), `models.py`, `db.py`, `config.py`. Không có tách domain / ports / adapters.
- Không có `pyproject.toml`; dùng `requirements.txt` + `pytest.ini`. Không có ruff, mypy.
- Lược đồ DB tạo bằng `Base.metadata.create_all` trong `main.py`, **không có migration**.
- Test: 4 file trong `backend/tests/` (auth, problems, submissions, assistant), chạy với DB Postgres thật (`infra/initdb/01-test-database.sql`).

**Web** `web/` — Next.js 15 + React 19 + Tailwind 4. Có `typecheck`, chưa có lint, chưa có test.

## 2. Danh sách vi phạm theo quy tắc

| Mã | Mức | Hiện trạng | Vị trí |
|---|---|---|---|
| S1 | BẮT BUỘC | Code ở `backend/ktoxz/`, không phải `src/<gói>/` | toàn backend |
| S2, S5 | BẮT BUỘC | Thiếu `pyproject.toml`, file khóa phiên bản, workflow CI | gốc repo |
| S3 | BẮT BUỘC | README cần kiểm đủ 4 mục | `README.md` |
| S4 | BẮT BUỘC | Có ≥2 tầng (backend, web, worker) nhưng chưa có `docs/ARCHITECTURE.md` | `docs/` |
| A1, A2 | BẮT BUỘC | Router chứa truy vấn và logic nghiệp vụ trực tiếp (vd. `routers/problems.py` 384 dòng); không có tầng domain | `routers/*` |
| A3 | BẮT BUỘC | `run_service.py` vừa điều phối run vừa gọi DB, model provider, SSE | `services/run_service.py` (641 dòng) |
| A4 | BẮT BUỘC | Chỉ có `OllamaProvider` cố định; model provider và judge client chưa qua Strategy + Registry (kiểm A10: nếu chưa có biến thể thứ hai thì ghi ngoại lệ thay vì thêm pattern) | `model_provider.py`, `judge_client.py` |
| A5 | BẮT BUỘC | Vòng đời run (tạo → chạy → stream → finalize/failed) và job chấm bài (claim → process → heartbeat) là quy trình bước cố định, chưa dùng Template Method | `run_service.py`, `worker.py` |
| A7, A8 | BẮT BUỘC | 7 singleton toàn cục `global _x` (`_engine`, `_session_factory`, `_service`, `_client` ×2, `_provider`, `_executor`) và dict `_login_attempts` thay đổi được | `db.py`, `services/*`, `auth_service.py:119` |
| P2, P3, P5 | BẮT BUỘC | Chưa có ruff, ruff format, mypy trong CI | — |
| P4 | BẮT BUỘC | Thiếu type hint: `db` không kiểu, `dict` trần ở `run_service.py` (`_emit`, `_upsert_tool_run`, `_gather_history`) | `run_service.py` |
| P6 | BẮT BUỘC | Nhiều `# noqa: BLE001` không có lý do | `agent_tools.py` ×6, `misc.py` ×2, `auth.py:80` |
| P7 | BẮT BUỘC | `dict` trần đi vào/ra domain (payload event, tool run, history) | `run_service.py`, `agent_tools.py` |
| E1 | BẮT BUỘC | `except Exception` rộng; cần kiểm từng chỗ có log + ném lại chưa | `db.py:55`, `security.py:24`, `auth.py:80`, `misc.py`, `agent_tools.py` |
| E2 | BẮT BUỘC | Exception rải rác (`ApiError`, `JudgeUnavailable`, `ModelProviderError`), chưa có cây lỗi chung của repo | `services/*` |
| E3 | BẮT BUỘC | Cần kiểm: khi Ollama/testgen không sẵn sàng có fallback âm thầm không | `model_provider.py`, `judge_client.py` |
| E4 | BẮT BUỘC | Kiểm timeout + retry giới hạn cho mọi lời gọi httpx | `judge_client.py`, `testgen_client.py`, `model_provider.py` |
| C1, C4 | BẮT BUỘC | `config.py` có giá trị mặc định là host/cổng/DSN kèm mật khẩu (`localhost:5433`, `127.0.0.1:8000`, `localhost:11434`) | `config.py:25-38` |
| D2, D5 | BẮT BUỘC | Không có migration; CI không kiểm lệch model ↔ migration | `main.py:30` |
| X1, V3 | BẮT BUỘC | Output của assistant cần kiểm có đủ `model_id`, `revision`, `serving_mode`, `prompt_version` | `run_service.py`, `models.py` |
| T3 | BẮT BUỘC | Test dùng Postgres thật, chưa có fake qua port; test không tách đơn vị / tích hợp | `backend/tests/` |
| T4 | BẮT BUỘC | Chưa có marker cho test cần dịch vụ thật (Ollama, testgen) | `pytest.ini` |
| V1 | BẮT BUỘC | Kiểm `/healthz` có trả trạng thái DB, testgen, Ollama | `routers/misc.py` |

## 3. Điểm cần chủ repo quyết định (không tự làm)

1. **Thêm Alembic.** Đây là đổi cách quản lý lược đồ (mục cấm số 1, D3). Đề xuất: migration đầu tiên là *baseline* khớp đúng lược đồ `create_all` hiện tại, không đổi cột nào.
2. **Đổi `backend/ktoxz/` → `src/ktoxz/`** (S1). Ảnh hưởng `scripts/start-ktoxzjudge.ps1`, Docker, đường dẫn import test. Hoặc ghi ngoại lệ trong `CONVENTIONS.md`.
3. **Ghi thêm trường `model_id`, `revision`, `serving_mode`, `prompt_version` vào run** nếu đang thiếu: là đổi lược đồ (D3) và đổi định dạng output → cần duyệt.
4. **Hợp đồng API với `guidelet-testgen`** (`/api/testgen`, judge HTTP): giữ nguyên trong refactor (mục cấm số 6).
5. **Mức type check**: `mypy --strict` ngay (đề xuất mục 14.1 cho repo mới) hay bật dần theo module.
6. **Phần web (TypeScript)**: công cụ lint/format (đề xuất ESLint `next/core-web-vitals` + Prettier, `tsc --noEmit` strict) ghi vào `CONVENTIONS.md`.

## 4. Lộ trình PR (mỗi bước một PR, base `main`)

### R-b — công cụ, không đổi logic

| PR | Nhánh | Nội dung |
|---|---|---|
| b1 | `ci-baseline` | Workflow CI chạy test hiện có (service Postgres) + `tsc --noEmit`. Đảm bảo xanh trước (R4) |
| b2 | `python-tooling-pyproject` | `pyproject.toml` (Python 3.12, deps, cấu hình ruff/mypy/pytest), file khóa (`uv.lock`), bỏ `pytest.ini`/`requirements.txt`. CI thêm `ruff check` |
| b3 | `ruff-format-backend` | Chỉ chạy `ruff format`, không đổi logic (R7) |
| b4 | `ruff-lint-fixes` | Sửa lỗi ruff `E4,E7,E9,F,I,B,UP`; thêm lý do cho mọi `noqa` (P6) |
| b5 | `mypy-backend` | Thêm mypy, bổ sung type hint (P4); CI chạy mypy |
| b6 | `web-lint-format` | ESLint + Prettier cho `web/`, PR format riêng |
| b7 | `alembic-baseline` | *(nếu được duyệt ở mục 3.1)* Alembic + migration baseline; CI chạy migration trên DB rỗng và `alembic check` (D5) |

### R-c — cấu trúc và pattern (trước mỗi PR: viết test ghi hành vi hiện tại, R6)

| PR | Nhánh | Nội dung |
|---|---|---|
| c1 | `characterization-tests` | Test ghi hành vi hiện tại cho `run_service`, `worker`, `agent_tools`, `judge_client` (dùng fake HTTP). Thêm marker `integration` (T4) |
| c2 | `domain-errors` | Cây exception `KtoxzError` → `NotFound`, `Forbidden`, `JudgeUnavailable`, `ModelUnavailable`…; adapter đổi lỗi httpx/SQLAlchemy; một exception handler ở `main.py` giữ nguyên mã HTTP và body hiện tại (E1, E2) |
| c3 | `ports-adapters-layout` | Tạo `domain/`, `ports/`, `adapters/`. Port: `ProblemRepository`, `SubmissionRepository`, `RunRepository`, `JudgeGateway`, `TestgenGateway`, `ChatModel`, `EventSink`, `Clock`. Adapter: SQLAlchemy, httpx testgen, Ollama. Domain không import FastAPI/SQLAlchemy/httpx (A1–A3) |
| c4 | `dependency-injection-container` | Bỏ 7 singleton `global`: tạo các đối tượng một lần trong lifespan, gắn `app.state`, inject qua `Depends`. Rate limit login chuyển thành đối tượng có `Clock` được inject (A7, A8) |
| c5 | `thin-routers` | Router chỉ parse request (Pydantic) → gọi use case → serialize. Chuyển logic từ `problems.py`, `submissions.py`, `users.py`, `assistant.py` sang domain service (A1, P7, P11) |
| c6 | `run-lifecycle-template` | Tách `run_service.py`: `RunLifecycle` (Template Method: prepare → execute → stream → finalize/fail), `SseStream`, `ThreadTitler`. `_emit`/`_upsert_tool_run` nhận model Pydantic thay vì `dict` (A5, P7) |
| c7 | `judge-job-lifecycle` | `worker.py`: claim → process → heartbeat → finalize theo cùng khung; timeout + retry giới hạn cho judge (A5, E4) |
| c8 | `agent-tool-registry` | 9 tool trong `agent_tools.py` thành lớp riêng + registry; gom 6 khối `try/except` lặp thành một decorator có log. `RunScope` truyền vào thay vì đọc biến ngữ cảnh toàn cục (A4, A8) |
| c9 | `model-provider-registry` | *(chỉ khi có biến thể thứ hai, theo A10)* Strategy + Registry cho model provider, chọn qua YAML/env |
| c10 | `config-validation` | `config.py`: bỏ mặc định host/DSN có mật khẩu, bắt buộc khai báo qua env, sai thì dừng (C1, C4). Tên biến môi trường giữ nguyên (mục cấm số 2) |

### R-d — tài liệu

| PR | Nhánh | Nội dung |
|---|---|---|
| d1 | `docs-architecture-readme` | `docs/ARCHITECTURE.md` (sơ đồ tầng, chiều phụ thuộc, điểm mở rộng: thêm tool, thêm provider); README đủ 4 mục (S3, S4); `.env.example` chỉ có tên + mô tả (C3) |

## 5. Không đổi trong toàn bộ refactor

- Lược đồ DB (trừ khi mục 3.1/3.3 được duyệt), tên biến môi trường trong `.env.example`.
- Đường dẫn, trường, mã lỗi của API backend mà `web/` và `guidelet-testgen` đang dùng.
- Định dạng sự kiện SSE (`seq`, `event_type`, `payload`) mà `web/features/generation-progress` đang đọc.
- Cách chấm (verdict) trả về từ testgen.

## 6. Mỗi PR phải có

Phạm vi, thay đổi chính, cách kiểm kèm bằng chứng (log CI), mục "Rà design pattern", việc còn thiếu (G8, A11). Test cũ qua mà không sửa phần kiểm tra (R1, T5).
