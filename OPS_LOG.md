# OPS LOG

## 2026-11-22T19:15:11Z — Deploy KtoxzJudge lên A6000 (Việc K, bước 3)

- **Host:** `a6000` (`megalab-HP-Z8-G4-Workstation`, Tailscale `100.100.88.46`, user `thanhkhoi`, `uid=1001`, `gid=1001`)
- **Đường dẫn triển khai:** `/mnt/thanhkhoi/guidlet-judge`
- **Đường dẫn dữ liệu (bind mount):** `/mnt/thanhkhoi/ktoxzjudge/pgdata` (Postgres 17) và `/mnt/thanhkhoi/ktoxzjudge/app` (harness workspace)
- **Compose:** `infra/compose.a6000.yml` (`--env-file .env`, quyền `600`, `restart: "no"`, không dùng GPU, giới hạn CPU `postgres=1.0`, `backend=1.0`, `worker=0.5`, `web=0.5`)
- **Cổng lắng nghe (100% `127.0.0.1`):**
  - `127.0.0.1:5433` — `ktoxzjudge-postgres`
  - `127.0.0.1:8084` — `ktoxzjudge-backend` (`network_mode: host`)
  - `127.0.0.1:3001` — `ktoxzjudge-web` (`network_mode: host`)
  - `ktoxzjudge-worker` không mở cổng (`network_mode: host`)
- **Systemd user units (`~/.config/systemd/user/`):**
  - `ktoxzjudge.service` (`active (running)`, `disabled` lúc boot để không tự bật trong 06:00–12:00)
  - Drop-in `guidelet-start.service.d/ktoxzjudge.conf` và `guidelet-stop.service.d/ktoxzjudge.conf` gắn vào lịch `guidelet-start.timer` (12:00) / `guidelet-stop.timer` (05:50), không sửa unit của `vllm-gemma4`, `testgen-api`, `codegen-service`
- **Commit deploy:** `10c30ae742c600feb4e45ec634f7e936d385ddaf`
- **Docker image IDs:**
  - `ktoxzjudge-backend:local`: `sha256:4746df69602a2b1c6b105222e24fbc5ac2f06023db5adfbaf778e420a5cb69c2`
  - `ktoxzjudge-web:local`: `sha256:49a7f3b9e9bdad05bfe871fc65bb5f67da3b8a113fadcaf0ed14a712be480e9a`
  - `postgres:17-alpine`: `sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73`
- **vLLM thực tế (`GET http://100.100.88.46:8001/v1/models`, chỉ đọc):**
  - `id`: `google/gemma-4-31B-it`
  - `max_model_len`: `8192` (khớp `.env`: `KTOXZ_LLM_CONTEXT_WINDOW=8192`, `KTOXZ_LLM_MAX_INPUT_TOKENS=6144`, `KTOXZ_LLM_MAX_OUTPUT_TOKENS=2048`, D23.5)
  - Đã bật `--enable-auto-tool-choice --tool-call-parser gemma4` (D23.1)
- **Kết quả smoke thật (`2026-11-22T19:05Z–19:15Z`, không lộ secret):**
  - `GET http://127.0.0.1:8084/api/ready` → `200`: `{"ready":true,"checks":{"database":true,"llm":{"ready":true,"provider":"openai","model":"google/gemma-4-31B-it"},"ollama":true,"testgen":true}}`
  - `GET http://127.0.0.1:3001/` → `200`
  - Nộp 3 bài trên bài mẫu `tong-hai-so` (`prb_5eb4d9a0af26478c86d1d2cef27b050c`):
    - `cpp20` AC (`sub_259301ca13e5487ab3e7c38bc33f8da0`): `verdict=AC`, `score=3/3`, `4.52s`
    - `cpp20` CE (`sub_c45bb74632074fbcb50d47e4f09df02a`): `verdict=CE`, `score=0/3`, `compileOutput` 496 ký tự, `19.69s`
    - `python3` AC (`sub_142f14f9b4f343a2b04857cfa6b3369b`): `verdict=AC`, `score=3/3`, `21.25s`
  - Chat thường qua vLLM từ container `ktoxzjudge-backend`: `model=google/gemma-4-31B-it`, `0.64s`, trả lời `"2 + 3 bằng 5."`
  - Trợ lý có tool (`run_a90e72f2c11547e29afbfa627b73ab64`): `status=completed`, `18.83s`, gọi `search_statements` → `get_problem` (đều `finished`), `usage={input_tokens: 6587, output_tokens: 122}`, trả đúng giới hạn `1000ms` và yêu cầu tính tổng `a + b`
  - `docker stats --no-stream`: tổng CPU 4 container `1.25%` (`postgres 0.26%`, `backend 0.28%`, `worker 0.71%`, `web 0.00%`); `nvidia-smi` không có process của KtoxzJudge

## 2026-11-23T12:00:31Z — Cập nhật bước 3b (lọc kênh suy nghĩ Gemma 4, giữ tóm tắt hội thoại, bỏ khóa `ollama` ở `/api/ready`)

- **Commit deploy:** `3edcb6f3a8f7ce9715cb96022c3a0df3273e0bb5`
- **Docker image ID mới (`ktoxzjudge-backend:local`):** `sha256:ed5d30096a57654c9920e0f02d17823876e4f6bb201021834e026f6666626ecb`
- **Thay đổi:**
  - Lọc khối `<|channel>thought ... <channel|>` dùng chung ở adapter (`thought_filter.py`) cho cả `HarnessService.stream` và `OpenAIChatProvider.chat`.
  - Thay `_FilteredToolsMiddleware` bằng `_ToolFilteringSummarizationMiddleware(SummarizationMiddleware)` (lọc 16 tool bị tắt trước khi đếm ngân sách, giữ nguyên tóm tắt theo ngưỡng `KTOXZ_LLM_MAX_INPUT_TOKENS`, không số cứng).
  - Bỏ khóa `"ollama"` khỏi `/api/ready` (chỉ giữ `checks.llm`).
- **Kết quả smoke thật (`2026-11-23T12:00Z–12:02Z`, thread `thd_aa9ef4c1830a42679fb5cb682ab014a0`):**
  - `GET http://127.0.0.1:8084/api/ready` → `200`: `{"ready":true,"checks":{"database":true,"llm":{"ready":true,"provider":"openai","model":"google/gemma-4-31B-it"},"testgen":true}}`
  - Tiêu đề tự sinh sau lượt 1 (`thread_autotitled`): `'Thông tin bài Tổng hai số'` (không chứa thẻ kênh suy nghĩ).
  - Hội thoại 12 lượt liên tiếp (24 messages): **12/12 `completed`**, `0` lần lộ `<|channel>`, tool (`search_statements`, `get_problem`, `list_submissions`, `get_queue_status`, `get_submission_result`, `list_problems`) hoạt động bình thường.
  - Tóm tắt tự động chạy 2 lần ở `ctx=8192`:
    - `2026-11-23T12:01:31Z`: `harness_summarization_triggered cutoff_index=47` (lượt 6 → lượt 7 `input_tokens` giảm còn `3836`)
    - `2026-11-23T12:02:22Z`: `harness_summarization_triggered cutoff_index=95` (lượt 9 → lượt 10 `input_tokens` giảm còn `3759`)
  - `docker stats --no-stream`: `postgres 0.22%`, `backend 0.27%`, `worker 0.71%`, `web 0.00%`; `nvidia-smi` không có process của KtoxzJudge.
## 2026-11-25T08:08Z (D25.1) — Dựng song song KtoxzJudge trên `gpu3` (24/7)

- **Host:** `gpu3` (Ubuntu 24.04.5 LTS, Intel i7-7820X 8C/16T, RAM 31 GiB, đĩa trống 187 GiB, Tailscale `100.119.224.107`, user `hau`, `uid=1000`, `gid=1000`, `Linger=yes`)
- **Đường dẫn triển khai:** `/home/hau/guidlet-judge`
- **Đường dẫn dữ liệu (bind mount):** `/home/hau/guidelet-data/ktoxzjudge/pgdata` (Postgres 17) và `/home/hau/guidelet-data/ktoxzjudge/app` (harness workspace); bản dump di trú tại `/home/hau/guidelet-data/ktoxzjudge/backups/a6000-migration.dump` (`chmod 600`)
- **Di trú Postgres:** lấy snapshot chỉ đọc từ `/mnt/thanhkhoi/ktoxzjudge/pgdata` trên A6000 (container A6000 đã dừng sạch lúc `05:50:02`), tạo `pg_dump -Fc` (46 KB) trên staging và `pg_restore --clean --if-exists` vào `ktoxzjudge-postgres` trên `gpu3`; đối chiếu đủ 12 bảng (`problems=1`, `testcases=3`, `users=1`, `submissions=3`, `assistant_threads=5`, `assistant_messages=32`, `runs=16`, `run_events=205`, `tool_runs=14`, `judge_jobs=3`, `test_results=6`, `sessions=5`).
- **Compose:** `infra/compose.a6000.yml` (`--env-file .env`, quyền `600`, không dùng GPU, giới hạn CPU `postgres=1.0`, `backend=1.0`, `worker=0.5`, `web=0.5`)
- **Cổng lắng nghe (100% `127.0.0.1`, xác minh qua `ss -ltnp`):**
  - `127.0.0.1:5433` — `ktoxzjudge-postgres`
  - `127.0.0.1:8084` — `ktoxzjudge-backend` (`network_mode: host`)
  - `127.0.0.1:3001` — `ktoxzjudge-web` (`network_mode: host`)
  - `ktoxzjudge-worker` không mở cổng (`network_mode: host`), trỏ máy chấm về bản `gpu3` `http://127.0.0.1:8010`, LLM trỏ về vLLM A6000 `http://100.100.88.46:8001/v1`
- **Systemd user unit (`~/.config/systemd/user/`):**
  - `ktoxzjudge.service` (`active (running)`, `enabled` 24/7, `Wants/After=testgen-api.service`, không dùng timer)
- **Commit deploy:** `4cb33130f0f217ba8e24ef4ea2eb21e8e7ad617a`
- **Docker image IDs (`gpu3`):**
  - `ktoxzjudge-backend:local`: `sha256:aad1b73e867b4a6010399728c58a4e85bfc351393c0476af72485beb815abb13`
  - `ktoxzjudge-web:local`: `sha256:8acc58bf6e6850c1d13e88d9b17fff363c70ca6898f7892bc0c487cb48f01ff6`
  - `postgres:17-alpine`: `sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73`
- **Kết quả smoke thật (`2026-11-25T08:07Z–08:09Z`, không lộ secret):**
  - `GET http://127.0.0.1:8084/api/ready` → `200`: `{"ready":true,"checks":{"database":true,"llm":{"ready":false,"provider":"openai","model":"google/gemma-4-31B-it"},"testgen":true}}`
  - `GET http://127.0.0.1:3001/` → `200`
  - Nộp 2 bài trên bài mẫu di trú `tong-hai-so` (`prb_5eb4d9a0af26478c86d1d2cef27b050c`, chấm qua `testgen-api` trên `gpu3`):
    - `cpp20` AC (`sub_88d3a8ccdbae44c7aac1b59fa83132e9`): `verdict=AC`, `score=3`, `3.12s`
    - `cpp20` CE (`sub_8a3ce47c116e407ab8c807cc9d503d5e`): `verdict=CE`, `score=0`, `compileOutput` 171 ký tự, `2.06s`
  - Trợ lý AI 1 lượt (`thd_463311d01f8f441f9362ad35673f5c9c` / `run_722f5d8684944fef966c7775d814e079`): `status=failed`, báo lỗi rõ `"Model chưa sẵn sàng (google/gemma-4-31B-it) — vui lòng thử lại sau ít phút."` do `vllm-gemma4.service` trên A6000 đang tắt từ `2026-11-24 13:36` (không đụng vLLM A6000).
- **Trạng thái cắt chuyển:** chạy song song trên `gpu3`; **chưa gỡ drop-in trên A6000** (`guidelet-start.service.d/ktoxzjudge.conf`, `guidelet-stop.service.d/ktoxzjudge.conf`) chờ smoke trợ lý AI đạt sau khi `vllm-gemma4.service` hoạt động lại.
