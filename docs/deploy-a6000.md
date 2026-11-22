# Triển khai KtoxzJudge trên A6000

Không ghi secret vào tài liệu này hay commit file `.env`. Mọi mật khẩu và khóa nằm trong `/mnt/thanhkhoi/guidlet-judge/.env` (`chmod 600`).

## Kiến trúc trên A6000

- **Host & user:** máy A6000 (`thanhkhoi`, `uid=1001`, `gid=1001`), Docker rootful với containerd tại `/mnt/thanhkhoi/containerd`.
- **Chỉ dùng CPU, không đụng GPU:** không khai báo GPU device trong `infra/compose.a6000.yml`; tổng giới hạn CPU mặc định của cả 4 container là `3.0` vCPU (`postgres=1.0`, `backend=1.0`, `worker=0.5`, `web=0.5`) để không lấn máy chấm và job CPU RL-1.
- **Mọi cổng chỉ bind `127.0.0.1` (V5, D22.9):**

| Thành phần | Container | Cổng lắng nghe | Ghi chú |
|---|---|---|---|
| Postgres 17 | `ktoxzjudge-postgres` | `127.0.0.1:5433` | Volume dữ liệu tại `${KTOXZ_DATA_ROOT}/pgdata` |
| Backend FastAPI | `ktoxzjudge-backend` | `127.0.0.1:8084` | `network_mode: host`, tự tạo bảng + seed khi khởi động (không thêm migration, D3) |
| Judge worker | `ktoxzjudge-worker` | *(không mở cổng)* | `network_mode: host`, chấm qua `http://127.0.0.1:8010` |
| Web Next.js | `ktoxzjudge-web` | `127.0.0.1:3001` | `network_mode: host`, `next start -H 127.0.0.1 -p 3001` |

- **Dịch vụ dùng chung sẵn có trên A6000 (không sửa unit hay khởi động lại từ repo này):**
  - Máy chấm `testgen-api.service`: `http://127.0.0.1:8010` (khóa tại `~/.config/testgen/api.env`, quyền `600`).
  - vLLM `vllm-gemma4.service`: `http://100.100.88.46:8001/v1` (IP Tailscale, khóa tại `/mnt/thanhkhoi/vllm-gemma4/api.key`, quyền `600`, do phiên M2-FT quản lý 23–27/11).
  - `backend` / `worker` dùng `network_mode: host` nên gọi thẳng được cả `127.0.0.1:8010` lẫn `100.100.88.46:8001`.

> **Lưu ý vận hành khi vLLM Gemma tắt (D23.5):** Khi M2-FT dừng `vllm-gemma4.service` để chạy Qwen judge hoặc QLoRA, trợ lý AI không có model và sẽ trả lỗi rõ `"Model chưa sẵn sàng (...)"` — đây là hành vi chấp nhận được. `ktoxzjudge.service` chỉ khai báo `After=vllm-gemma4.service` (không `Requires=`), nên việc nộp bài và chấm bài vẫn chạy bình thường.

## 1. Chuẩn bị mã nguồn và thư mục dữ liệu

> Chỉ chạy thao tác build/khởi động/smoke trong khung **12:00–05:50** (giờ Việt Nam). Không đụng vLLM hay process GPU của người khác.

```bash
mkdir -p /mnt/thanhkhoi/ktoxzjudge/pgdata /mnt/thanhkhoi/ktoxzjudge/app/harness
cd /mnt/thanhkhoi/guidlet-judge
```

## 2. Tạo file `.env` (`chmod 600`, nhập ẩn)

Không dán secret ra terminal hay log. Dùng `read -s` cho mật khẩu mới và đọc trực tiếp khóa từ các file quyền `600` đã có sẵn trên máy:

```bash
cd /mnt/thanhkhoi/guidlet-judge
umask 077
read -rsp "KTOXZ_POSTGRES_PASSWORD: " PG_PASS; echo
read -rsp "KTOXZ_ADMIN_PASSWORD (>=8 chars): " ADMIN_PASS; echo
set -a; source "$HOME/.config/testgen/api.env"; set +a
VLLM_KEY="$(tr -d '\r\n' < /mnt/thanhkhoi/vllm-gemma4/api.key)"

cat > .env <<EOF
KTOXZ_APP_ENV=development
KTOXZ_API_HOST=127.0.0.1
KTOXZ_API_PORT=8084
KTOXZ_WEB_PORT=3001
KTOXZ_WEB_ORIGIN=http://127.0.0.1:3001,http://localhost:3001
KTOXZ_ADMIN_USERNAME=admin
KTOXZ_ADMIN_PASSWORD=${ADMIN_PASS}
KTOXZ_POSTGRES_USER=ktoxzjudge
KTOXZ_POSTGRES_PASSWORD=${PG_PASS}
KTOXZ_POSTGRES_DB=ktoxzjudge
KTOXZ_POSTGRES_PORT=5433
KTOXZ_DATABASE_URL=postgresql+asyncpg://ktoxzjudge:${PG_PASS}@127.0.0.1:5433/ktoxzjudge
KTOXZ_DATA_ROOT=/mnt/thanhkhoi/ktoxzjudge
KTOXZ_UID=1001
KTOXZ_GID=1001
KTOXZ_POSTGRES_CPUS=1.0
KTOXZ_BACKEND_CPUS=1.0
KTOXZ_WORKER_CPUS=0.5
KTOXZ_WEB_CPUS=0.5
KTOXZ_TESTGEN_API_URL=http://127.0.0.1:8010
KTOXZ_TESTGEN_API_KEY=${TESTGEN_API_KEY}
KTOXZ_LLM_PROVIDER=openai
KTOXZ_LLM_BASE_URL=http://100.100.88.46:8001/v1
KTOXZ_LLM_MODEL=google/gemma-4-31B-it
KTOXZ_LLM_API_KEY=${VLLM_KEY}
KTOXZ_LLM_CONTEXT_WINDOW=8192
KTOXZ_LLM_MAX_INPUT_TOKENS=6144
KTOXZ_LLM_MAX_OUTPUT_TOKENS=2048
NEXT_PUBLIC_PLATFORM_API_URL=
NEXT_PUBLIC_TESTGEN_API_URL=/api/testgen
EOF
chmod 600 .env
unset PG_PASS ADMIN_PASS TESTGEN_API_KEY VLLM_KEY
```

### Đổi ngân sách token khi vLLM chuyển về `max_model_len=16384` (D23.5)

Trong giai đoạn 23–27/11, vLLM chạy `max_model_len=8192` nên `.env` đặt `8192 = 6144 + 2048`. Khi vLLM tăng lại `max_model_len` lên `16384` (kiểm tra bằng `GET /v1/models` chỉ đọc), cập nhật 3 dòng trong `.env` rồi khởi động lại `ktoxzjudge.service`:

```bash
KTOXZ_LLM_CONTEXT_WINDOW=16384
KTOXZ_LLM_MAX_INPUT_TOKENS=12288
KTOXZ_LLM_MAX_OUTPUT_TOKENS=4096
```

```bash
systemctl --user restart ktoxzjudge.service
```

> Lưu ý: `KTOXZ_APP_ENV=development` giữ cookie phiên hoạt động qua HTTP trên SSH port-forward (`127.0.0.1`). Chỉ đặt `production` khi chạy sau reverse proxy HTTPS.

## 3. Build image và cài systemd user unit

Không sửa unit của `vllm-gemma4`, `testgen-api`, `codegen-service`, `guidelet-start` hay `guidelet-stop`. Gắn `ktoxzjudge.service` vào lịch 12:00 / 05:50 bằng drop-in:

```bash
cd /mnt/thanhkhoi/guidlet-judge
docker compose -f infra/compose.a6000.yml --env-file .env config -q
docker compose -f infra/compose.a6000.yml --env-file .env build

mkdir -p ~/.config/systemd/user/guidelet-start.service.d ~/.config/systemd/user/guidelet-stop.service.d
cp deploy/systemd/ktoxzjudge.service ~/.config/systemd/user/ktoxzjudge.service
cp deploy/systemd/guidelet-start.service.d/ktoxzjudge.conf ~/.config/systemd/user/guidelet-start.service.d/ktoxzjudge.conf
cp deploy/systemd/guidelet-stop.service.d/ktoxzjudge.conf ~/.config/systemd/user/guidelet-stop.service.d/ktoxzjudge.conf
systemctl --user daemon-reload
# KHÔNG enable ktoxzjudge.service để tránh tự bật lúc boot trong khung 06:00-12:00.
```

## 4. Bật, tắt và xem log

```bash
# Bật (trong khung 12:00-05:50)
systemctl --user start ktoxzjudge.service

# Tắt
systemctl --user stop ktoxzjudge.service

# Trạng thái unit & timer
systemctl --user status ktoxzjudge.service --no-pager
systemctl --user list-timers --all --no-pager

# Xem log
journalctl --user -u ktoxzjudge.service -n 100 --no-pager
docker compose -f /mnt/thanhkhoi/guidlet-judge/infra/compose.a6000.yml --env-file /mnt/thanhkhoi/guidlet-judge/.env logs -f --tail=100

# Kiểm tra sẵn sàng và cổng
curl -sS http://127.0.0.1:8084/api/ready
ss -ltnp | grep -E ':(3001|5433|8084)\b'
docker stats --no-stream ktoxzjudge-postgres ktoxzjudge-backend ktoxzjudge-worker ktoxzjudge-web
```

## 5. Truy cập cho Khôi (SSH port-forward, D22.9)

KtoxzJudge chỉ nghe trên `127.0.0.1` của A6000, không mở public hay Tailscale Serve. Từ máy cá nhân, mở SSH port-forward cho cả web (`3001`) và API (`8084`):

```bash
ssh -N -L 3001:127.0.0.1:3001 -L 8084:127.0.0.1:8084 thanhkhoi@100.100.88.46
```

(Nếu đã cấu hình host alias `a6000` trong `~/.ssh/config`, có thể chạy `ssh -N -L 3001:127.0.0.1:3001 -L 8084:127.0.0.1:8084 a6000`.)

Sau đó mở trình duyệt tại `http://127.0.0.1:3001` (hoặc `http://localhost:3001`). Vì `NEXT_PUBLIC_PLATFORM_API_URL` để trống, web sẽ tự gọi API tại cùng host cổng `8084`.

## 6. Cập nhật phiên bản

```bash
cd /mnt/thanhkhoi/guidlet-judge
git fetch origin && git switch main && git pull --ff-only
docker compose -f infra/compose.a6000.yml --env-file .env build
systemctl --user restart ktoxzjudge.service
curl -sS http://127.0.0.1:8084/api/ready
```

## 7. Sao lưu và khôi phục cơ sở dữ liệu

```bash
mkdir -p /mnt/thanhkhoi/ktoxzjudge/backups
set -a; source /mnt/thanhkhoi/guidlet-judge/.env; set +a
TS=$(date -u +%Y%m%dT%H%M%SZ)
docker exec ktoxzjudge-postgres pg_dump -U "$KTOXZ_POSTGRES_USER" -d "$KTOXZ_POSTGRES_DB" -Fc \
  > "/mnt/thanhkhoi/ktoxzjudge/backups/ktoxzjudge-${TS}.dump"
chmod 600 "/mnt/thanhkhoi/ktoxzjudge/backups/ktoxzjudge-${TS}.dump"
```

Khôi phục từ file dump (chỉ chạy sau khi dừng `backend` và `worker`):

```bash
docker exec -i ktoxzjudge-postgres pg_restore -U "$KTOXZ_POSTGRES_USER" -d "$KTOXZ_POSTGRES_DB" --clean --if-exists \
  < /mnt/thanhkhoi/ktoxzjudge/backups/<file>.dump
```
