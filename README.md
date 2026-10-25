# KtoxzJudge

Vertical slice của một online judge: quản lý bài toán Markdown, import/chỉnh testcase, nộp Python/C++, hàng chờ, lịch sử và chấm điểm theo từng test. LLM service hiện vẫn là placeholder.

## Thành phần

- `Platform service` (`:8080`): CRUD bài toán/testcase, submission API và SQLite job queue.
- `Judge Worker`: dùng backend Docker của Final_TestcaseGenerator để compile/chạy Python 3 hoặc C++20, ghi verdict và điểm.
- `LLM placeholder` (`:8082`): health/capability contract, chưa gọi model.
- `Web` (`:3000`): trang chủ, trang bài riêng, hàng chờ, lịch sử và quản lý đề.

## Chạy local

Yêu cầu Node.js 22.13+, Python 3.12+, bản cài Final_TestcaseGenerator và Docker Linux engine local hoặc SSH tới máy chấm trong `config/judge.json` của Final_TestcaseGenerator.

```powershell
npm ci
npm run services:dev
```

Mở terminal thứ hai:

```powershell
npm run dev
```

Truy cập `http://localhost:3000`. Database được tạo tự động trong `data/ktoxzjudge.db`.

## Tài khoản và phân quyền

Lần chạy đầu hệ thống tạo account `admin`. Nếu chưa cấu hình biến môi trường, mật khẩu local tạm thời là `admin12345`; sau khi đăng nhập, mở `/account` để đổi ngay.

Nên cấu hình trước lần khởi động đầu tiên:

```powershell
$env:KTOXZJUDGE_ADMIN_USERNAME = "admin"
$env:KTOXZJUDGE_ADMIN_PASSWORD = "mot-mat-khau-manh"
npm run services:dev
```

- `ADMIN`: quản lý đề/testcase, tạo hoặc khóa tài khoản, đổi role và xem lịch sử toàn hệ thống.
- `USER`: nộp bài và chỉ xem hàng chờ/lịch sử của chính mình.
- Submission tồn tại trước migration được tự động gán cho account admin.
- Session được lưu phía server; trình duyệt chỉ giữ cookie `HttpOnly`.
- Mỗi lần nộp lưu nguyên source code. Từ `/submissions`, mở từng dòng để xem lại code, verdict tổng và kết quả từng testcase.

## ZIP testcase

ZIP không có manifest. Thư mục gốc chỉ chứa các cặp file đánh số:

```text
01.in
01.out
02.in
02.out
```

Mỗi số phải có đủ `.in` và `.out`. File import mới mặc định `Ẩn` và `1 điểm`; chỉnh visibility và điểm tại `/admin/problems`. Import lại cùng số chỉ cập nhật input/output, không ghi đè hai thiết lập này.

## Kiểm thử

```powershell
npm run typecheck
npm run test:services
npm test
```

## API chính

```text
GET    /api/v1/problems
POST   /api/v1/problems
GET    /api/v1/problems/{id}
PATCH  /api/v1/problems/{id}
DELETE /api/v1/problems/{id}
GET    /api/v1/problems/{id}/testcases
POST   /api/v1/problems/{id}/testcases
POST   /api/v1/problems/{id}/testcases/bulk
PATCH  /api/v1/testcases/{id}
DELETE /api/v1/testcases/{id}
POST   /api/v1/submissions
GET    /api/v1/submissions
GET    /api/v1/submissions/{id}
GET    /api/v1/queue
POST   /api/v1/auth/login
POST   /api/v1/auth/logout
GET    /api/v1/auth/me
PATCH  /api/v1/auth/password
GET    /api/v1/users                       # ADMIN
POST   /api/v1/users                       # ADMIN
PATCH  /api/v1/users/{id}                  # ADMIN
```

## Nhập bài và testcase từ Final_TestcaseGenerator

```powershell
npm run import:testgen -- --source D:\KLTN\Final_TestcaseGenerator --dry-run
npm run import:testgen -- --source D:\KLTN\Final_TestcaseGenerator
```

Công cụ quét toàn bộ `output/`, kể cả batch, chỉ chọn report có cả
`oracle_metrics.tpr_label_based >= 0.8` và `tnr_label_based >= 0.8`.
Nếu có nhiều report đạt chuẩn cho một bài, lấy report có thời gian sửa đổi mới
nhất. Không dùng metric LLM thay cho oracle. Test phải khớp từng hash và hash
cả suite trong report/`test-suite.lock.json`; các file `.in/.out` phải khớp
report. Đề, tiêu đề và giới hạn lấy từ `data/problems/<id>`; checker lấy từ
`checker.json` hoặc checker mặc định của generator. Hiện hỗ trợ TOKEN/EXACT;
profile khác sẽ dừng import để tránh đổi sai quy tắc chấm.

Import tạo backup SQLite nhất quán trước khi ghi, lưu provenance vào bảng
`testgen_imports` và báo cáo `outputs/testgen-import.json`. Tất cả test nhập
là test ẩn, mỗi test 1 điểm. Chạy lại cùng suite sẽ bỏ qua; bài đã tồn tại với
suite khác sẽ dừng và rollback, tránh thay đổi lịch sử submission.

Lệnh import ghi đường dẫn máy cục bộ vào `config/testgen.local.json` (gitignore).
Trên máy khác, đặt `TESTGEN_ROOT` hoặc chạy lại lệnh import. Backend mặc định
đọc `config/judge.json`, `sandbox.json` và `runtimes.json` của generator:
Docker local trước, SSH remote khi local không có Linux engine. Có thể ghi đè
bằng `TESTGEN_JUDGE_MODE=auto|local|remote`, `TESTGEN_JUDGE_HOST` và `PYTHON_BIN`.
Không chạy submission trực tiếp trên host. C++20 dùng image chung nhưng giữ
cờ `-std=gnu++20`; time/memory limit áp dụng theo bài, không nhân đôi Python.
Lỗi hạ tầng được retry theo cấu hình generator rồi ghi IE, không tính thành WA.
Worker gia hạn lease trong khi Docker/SSH đang làm việc. Thời gian hiển thị hiện
là thời gian thực của lời gọi chấm, bao gồm Docker/SSH và retry, chưa phải CPU time.

Sau khi sửa code, khởi động lại judge worker. Kiểm tra Docker thực tế:

```powershell
node scripts/smoke-testgen.mjs
```

Smoke test kiểm tra C++20/Python AC, WA, CE, TLE và RE; cần Docker/SSH hoạt động.
Kiểm thử auth cũng nộp bài thật qua Docker nên cần cùng cấu hình máy chấm.

Xem blueprint trong [PROJECT_DIRECTION_REPORT.md](./PROJECT_DIRECTION_REPORT.md).
