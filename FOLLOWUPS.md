# Việc để lại

| # | Việc | Liên quan | Ghi chú |
|---|---|---|---|
| 1 | Quyết định có thêm Alembic không, nếu có thì làm migration baseline khớp lược đồ hiện tại, rồi CI chạy `alembic upgrade` trên DB rỗng và `alembic check` | D2, D5, CONVENTIONS ngoại lệ 2 | Đổi cách quản lý lược đồ: cần chủ repo duyệt |
| 2 | Quyết định có đổi `backend/ktoxz/` sang `src/ktoxz/` không | S1, ngoại lệ 1 | Ảnh hưởng `scripts/start-ktoxzjudge.ps1` |
| 3 | Ghi `model_id`, `revision`, `serving_mode`, `prompt_version` cho run của trợ lý và trả các trường này trong response | X1, V3, ngoại lệ 6 | Đổi lược đồ và hợp đồng API |
| 4 | Thêm ESLint (`next/core-web-vitals`) và Prettier cho `web/`, kèm một PR format riêng | G6, R7, ngoại lệ 3 | Cần cài gói mới |
| 5 | `/healthz` mới chỉ trả trạng thái của chính backend; trạng thái các phụ thuộc nằm ở `/api/ready` | V1 | Thêm phụ thuộc vào `/healthz` là đổi hợp đồng API, cần báo phía gọi |
| 6 | `octop_harness` chỉ khai báo `language` là `'en'` hoặc `'zh'`; code vẫn truyền `'vi'` (có `type: ignore`) | nhánh `harness_v1` | Nhánh `harness_v1` đang sửa thành `'en'`; khi merge thì bỏ `type: ignore` |
| 7 | Script `scripts/export_class_diagram_*.py` và các file sơ đồ trong `docs/` chưa được commit; cần quyết định giữ hay bỏ | S6, S8 | Nằm ở working tree của nhánh `harness_v1` |
| 8 | `JudgeRequestError` (test/request quá lớn, 400/422) hiện ghi `IE` giống lỗi hạ tầng; trạng thái riêng cần đổi schema | D3, PR #2 | Cần duyệt đổi lược đồ trước khi thêm trạng thái tách khỏi `IE` |
| 9 | Đề xuất bật `--reasoning-parser gemma4` trên `vllm-gemma4.service` (A6000) để vLLM tách khối `<|channel>thought...<channel|>` sang `reasoning_content` ở tầng serving | PR #4 (bước 3b), M2-FT | Phiên M2-FT quản lý vLLM; hiện adapter `thought_filter.py` đã lọc sạch phía client |
