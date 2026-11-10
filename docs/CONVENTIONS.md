# Quy ước riêng của KtoxzJudge

Tài liệu này bổ sung cho [QUY-TAC-CODE.md](QUY-TAC-CODE.md) và không mâu thuẫn với nó.

## Công cụ

| Phần | Lint | Format | Type check | Test |
|---|---|---|---|---|
| `backend/` (Python 3.12) | `ruff check` (`E4,E7,E9,F,I,B,UP,BLE`) | `ruff format` | `mypy --strict` | `pytest` |
| `web/` (TypeScript, Next.js) | chưa có, xem Ngoại lệ 3 | chưa có, xem Ngoại lệ 3 | `tsc --noEmit` (`strict: true`) | chưa có |

Cấu hình ruff, mypy và pytest nằm trong `backend/pyproject.toml`. Phiên bản thư viện được khóa ở
`backend/uv.lock`.

## Quy ước code

- Phụ thuộc được dựng ở `ktoxz/container.py`. Router lấy chúng qua `Depends(get_container)` hoặc
  `Depends(get_db)`. Không gọi `get_settings()` bên trong hàm logic.
- Lỗi mới kế thừa `ktoxz.errors.KtoxzError`. Lỗi trả về client dùng `ApiError(code, message, status)`.
- Payload JSON tự do dùng alias `JsonDict` (`ktoxz/ports.py`), không viết `dict[str, Any]` rải rác.
- Thời gian lưu ở UTC (`models.utcnow`, `datetime.now(UTC)`).
- Test đơn vị đặt trong `tests/<tầng>/` và không dùng fixture `app` hay `database`.

## Ngoại lệ

| # | Quy tắc | Ngoại lệ | Lý do | Người duyệt |
|---|---|---|---|---|
| 1 | S1 (`src/<gói>/`) | Code nằm ở `backend/ktoxz/`, không phải `src/ktoxz/` | Đổi thư mục ảnh hưởng script khởi động, đường dẫn uvicorn và thói quen chạy; để chủ repo quyết (REFACTOR-PLAN mục 3.2) | chờ Khôi |
| 2 | D2, D5 (migration) | Lược đồ vẫn tạo bằng `Base.metadata.create_all`, chưa có Alembic | Thêm migration là đổi cách quản lý lược đồ, thuộc diện phải xin quyết định (D3). Đề xuất: baseline Alembic khớp lược đồ hiện tại | chờ Khôi |
| 3 | G6 (lint web) | `web/` chỉ có `tsc --noEmit` | Thêm ESLint và Prettier cần cài gói mới và thêm một PR format riêng cho web (R7) | chờ Khôi |
| 4 | A1 (tầng repository) | Router và service truy vấn trực tiếp qua `AsyncSession` | Mỗi bảng chỉ có một nơi ghi, nên tách repository lúc này chỉ thêm lớp trung gian (A10). Logic thuần đã tách sang `domain/` | chờ Khôi |
| 5 | E1 (bắt lỗi rộng) | `JobLifecycle.run_once` và `AssistantRun.execute` có `except Exception` | Đây là ranh giới job: lỗi bất kỳ được log rồi ghi vào job hoặc run (IE / failed) để tiến trình chạy tiếp; không nuốt im lặng | chờ Khôi |
| 6 | X1, V3 (`model_id`, `revision`, `serving_mode`, `prompt_version`) | Run của trợ lý chưa lưu bốn trường này | Thêm cột là đổi lược đồ (D3) và đổi định dạng output | chờ Khôi |
| 7 | A8 (trạng thái toàn cục) | `agent_tools.current_scope` là `ContextVar` | Giá trị riêng cho từng task asyncio. Tool do model gọi nên không nhận được phạm vi quyền qua tham số | chờ Khôi |
