# KtoxzJudge

Website và backend platform độc lập. TestcaseGenerator là service bên ngoài,
được nối bằng HTTP qua `TESTGEN_API_URL`; không cần Python, Docker hay đường dẫn
source của TestcaseGenerator trên máy chạy website.

- `/`: trang chủ và danh sách bài tập KtoxzJudge.
- `/problems/[id]`: workspace giải bài.
- `/admin/problems`: quản lý đề và testcase.
- `/submissions`, `/queue`, `/account`, `/login`: các route KtoxzJudge.
- `/chat`: AI Harness tạo statement, sinh testcase và chấm code.

Platform chạy tại `:8080`, web tại `:3000`. TestcaseGenerator thường chạy tại
`:8000`, có database, artifact và vòng đời riêng.

```powershell
Copy-Item .env.example .env.local
npm ci
npm run services:dev
# Terminal khác, cùng thư mục:
npm run dev
```

Không đặt API key vào biến `NEXT_PUBLIC_*`: route proxy đọc `TESTGEN_API_KEY`
ở server và không gửi secret xuống browser.

Trong `.env.local`, đặt `TESTGEN_API_URL` và `TESTGEN_API_KEY` trùng cấu hình
service TestcaseGenerator. `services:dev` và web cùng đọc file này.

## Máy chấm và ranh giới code

- View: `app/`, `features/`; trang chủ, admin, problem và bảng chấm được giữ lại.
- Controller: `services/platform/server.mjs` xác thực và điều phối request.
- Model/persistence: `services/shared/db.mjs` giữ account, problem và submission.
- `services/judge/port.mjs`: abstract interface `languages()` và `evaluate()`.
- `services/judge/http-adapter.mjs`: hiện thực interface bằng HTTP.
- `services/judge/worker.mjs`: xử lý queue và lưu verdict, không biên dịch source.

API liên kết:

| API TestcaseGenerator | Vai trò |
| --- | --- |
| `GET /v1/judge/languages` | Danh sách runtime do TestcaseGenerator quản lý |
| `POST /v1/judge/evaluate` | Chấm source và testcases, `mode: ONLINE_JUDGE` |
| `/v1/chats`, `/v1/generation-jobs`, `/v1/submissions` | AI harness và suite được chứng nhận |

Mọi API gửi header `X-API-Key` từ server. Ngôn ngữ dùng runtime ID từ catalog,
ví dụ `c`, `cpp20`, `cpp17`, `java`, `python3`. C/C++ compile với
`-DONLINE_JUDGE`; container có `ONLINE_JUDGE=1`. Website không sở hữu bảng lệnh
compile/run. `allowedLanguages` rỗng có nghĩa là cho phép mọi runtime từ service;
các bài cũ vẫn giữ giới hạn ngôn ngữ đã thiết lập.

Nếu service chấm lỗi, submission nhận `IE`, không bị tính thành `WA`/`AC`.
Nếu service bận, API trả `503` để lượt chấm có thể được retry. Input/output của
test ẩn không nằm trong API kết quả public.

## Kiểm thử

```powershell
npm test
npm run test:services
```

Các contract test dùng fake judge/HTTP để chạy độc lập với Docker. Để kiểm tra
thực tế, khởi động TestcaseGenerator và submit bài mẫu `tong-hai-so`.

`npm run import:testgen -- --source <folder>` là công cụ import snapshot thủ công,
không phải phụ thuộc runtime giữa hai repo. Dữ liệu SQLite, log và file build
không được commit. Git đã được khởi tạo; remote sẽ được đặt khi có URL repo mới.
