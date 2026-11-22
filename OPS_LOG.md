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
