# Kế hoạch viết lại KtoxzJudge từ đầu (v2) — nhánh `harness_v1`

> **BẢN DỰ THẢO 2** — viết lại hoàn toàn so với dự thảo 1 sau quyết định của tác giả:
> *"KAgent chỉ là phép thử, KtoxzJudge cần được code lại từ đầu."*
> Nghĩa là: KAgent (D:\Github\KAgent) = bản proof-of-concept chứng minh các pattern
> (harness agent, SSE, budgets, tool scoping) chạy được trên máy này. KtoxzJudge v2
> = sản phẩm thật, **thiết kế mới + code mới**, chỉ kế thừa bài học — không copy code.
>
> Ngày: 2026-10-25 · Trạng thái: chờ phê duyệt các quyết định [Q1]–[Q4] trước khi code.

---

## 1. Bối cảnh & hiện trạng (đã khảo sát 2026-10-25)

KtoxzJudge hiện tại (`D:\Github\KtoxzJudge`, nhánh `main`) là một prototype mỏng:

| Thành phần | Hiện trạng | Nhận định cho v2 |
|---|---|---|
| Web :3000 (vinext/Next, React 19) | trang account/admin/chat/login/problems/queue/submissions | viết lại, giữ danh mục tính năng |
| Platform :8080 (Node .mjs, 555 dòng) | auth, users, languages, problems, submissions, queue; **lưu trong bộ nhớ** (drizzle schema trống) | viết lại có DB thật |
| Judge worker (134 dòng) | adapter HTTP sang **testgen Docker runner** (Final_TestcaseGenerator) | giữ nguyên hướng: judge qua testgen runner, KHÔNG viết sandbox mới (đúng báo cáo định hướng: không chạy code người dùng trên host) |
| LLM :8082 | placeholder | thay bằng harness AI thật |
| productApi (web) | proxy Testcase API :8000 (`/v1/chats`, generation-jobs, submissions) | giữ hợp đồng, tích hợp sâu hơn |

Bài học từ phép thử KAgent (chỉ tham khảo pattern — không đưa code sang):
agent loop + tool denylist; run pipeline + SSE event store + Last-Event-ID + heartbeat;
cancel + lease recovery; recursion_limit ≈ siêu-bước (40 ≈ 3 lượt model), timeout,
loop-detection ×3, tool output budget không cắt giữa UUID; tool error trả về cho model tự sửa;
FE↔API hợp đồng phải khớp từng tên trường (bài học files[] và provider_status);
auto-title bóc ```json fence; model gọi đếm được qua log Ollama.

## 2. Nguyên tắc thiết kế v2

1. **AI-native**: harness assistant là tính năng lõi của website (không phải plugin),
   mọi dữ liệu judge/testgen đều truy vấn được qua tool của agent.
2. **Một backend gắn kết**: 1 service backend duy nhất (API + agent runtime + SSE),
   1 DB quan hệ thật, 1 judge worker tách biệt (qua HTTP như hiện nay).
3. **Bảo mật từ đầu**: mật khẩu argon2, cookie HttpOnly + CSRF double-submit,
   phân quyền admin/user, không lộ testcase ẩn qua API lẫn tool AI.
4. **Vận hành local-first**: chạy được một lệnh trên máy này (Ollama gemma4:31b-cloud
   + nomic-embed-text, Postgres), Docker Compose cho deps; không phụ thuộc dịch vụ trả phí.
5. **Ghi chép khóa luận**: mọi phase có checklist + bằng chứng vào `docs/harness_v1_log.md`.

## 3. Spec tính năng (F1–F8)

**F1 Nền tảng & auth**: đăng nhập/đăng xuất/đổi mật khẩu; phiên cookie HttpOnly;
CSRF cho mọi mutation; phân quyền admin/user; trang account. UI tiếng Việt, dark mode.

**F2 Problems (quản trị + duyệt)**: admin tạo/sửa bài (statement markdown + KaTeX,
limits, ngôn ngữ cho phép, testcase ẩn upload); người dùng duyệt danh sách/chi tiết;
input ẩn chỉ admin và judge được thấy.

**F3 Submissions & judge**: nộp Python/C++ qua web; queue job chấm qua testgen runner
(HTTP adapter như hiện tại — giữ sandboxes); verdict per-test (AC/WA/TLE/MLE/RE/CE),
thời gian, bộ nhớ; trang kết quả cập nhật tiến độ; rejudge (admin).

**F4 Queue & admin**: hàng đợi hiển thị, quản lý user (kích hoạt/khóa), thống kê nhanh.

**F5 Tích hợp testgen**: hợp đồng `productApi` hiện có (`/v1/chats`, generation-jobs,
submissions) tiếp tục hoạt động — v2 backend đứng trước Testcase API :8000 hoặc
nhúng thẳng client (quyết định nhỏ khi code P3, không đổi hợp đồng FE).

**F6 Harness Assistant (lõi AI — viết mới)**:
- Runtime agent đa lượt với provider Ollama; **denylist mọi tool hệ thống**, chỉ
  đăng ký tool riêng của KtoxzJudge.
- Run pipeline: `assistant_threads / messages / runs / run_events / tool_runs` trong DB;
  SSE token realtime + tool_started/finished + completed/failed/cancelled + heartbeat;
  Last-Event-ID resume; nút Dừng (cancel thật); hồi phục run treo khi khởi động.
- Budgets: recursion_limit 100, run timeout 600s, loop-detection ×3, tool output budget.
- Tools (đề xuất, scoped theo quyền user đang đăng nhập):
  `list_problems, get_problem, list_submissions, get_submission_result, get_queue_status,
  list_generation_jobs, get_generation_job, get_certified_suite, search_statements`
  — tất cả read-only, không lộ testcase ẩn, lỗi trả message thân thiện cho model tự sửa.
- Auto-title thread sau lượt đầu (kèm bóc fence JSON như đã rút ra ở KAgent).
- (Mở rộng sau v1: Mem0-like memory, RAG tài liệu — tách phase riêng nếu chọn.)

**F7 Ops**: healthz/ready, log struct, script start một lệnh, backup DB, `.env.example`.

**F8 Kiểm thử**: unit (auth, budget, tool scoping), integration (SSE, run lifecycle),
1 kịch bản e2e tự động; kiến trúc test như `tests/` hiện có của repo.

## 4. Kiến trúc đề xuất (chờ [Q1] chốt stack)

```
[Next.js web :3000 tiếng Việt]
   │  /api/v1/* (auth, problems, submissions, queue, admin)
   │  /api/v1/assistant/* (SSE runs, threads)
   ▼
[KtoxzJudge backend — MỘT service duy nhất]
   │  auth + CRUD + agent runtime (harness) + SSE + jobs queue
   ▼ Postgres (users, problems, submissions, queue, agent_*)
   ▼ Ollama :11434 (gemma4:31b-cloud; nomic nếu có RAG sau này)
   └─► Judge worker (độc lập) ──HTTP──► testgen Docker runner (Final_TestcaseGenerator)
   └─► Testcase API :8000 (generation jobs — khi chạy)
```

## 5. Lộ trình phase (checklist — mỗi việc 1 commit `v2(phaseN): …`)

**P0 — Chốt spec, scaffold**
- [ ] Chốt [Q1]–[Q4]; cập nhật file này mục "Thay đổi".
- [ ] Nhánh `harness_v1` từ `main`; scaffold backend + web + compose (Postgres) + `.env.example`.
- [ ] Lệnh chạy 1 phát: deps lên, migrate, seed admin, web+backend chạy.

**P1 — Nền tảng**: auth argon2 + session + CSRF + role; khung UI (layout, login, account);
bảng users/sessions; test auth.

**P2 — Problems + judge**: CRUD problems (admin) + duyệt (user); submissions → queue →
judge worker (HTTP testgen runner); trang verdict per-test; bảo mật testcase ẩn; test.

**P3 — Testgen integration**: productApi contract `/v1/chats`… hoạt động trên v2
(chat sản phẩm + generation job progress); test với Testcase API thật.

**P4 — Harness Assistant (F6)**: runtime + run pipeline + SSE + budgets + cancel +
9 tools + auto-title; UI assistant (stream, tool panel, lịch sử, Dừng); kiểm chứng
kịch bản: hỏi dữ liệu thật, tool chạy đúng scope quyền, hủy giữa chừng, quá budget.

**P5 — Admin/queue/ops hoàn thiện**: quản lý user, queue view, healthz/ready, backup,
script start; sạch log.

**P6 — Nghiệm thu & tài liệu**: toàn bộ test xanh; bảng kịch bản demo + evidence vào
`harness_v1_log.md`; README v2; cập nhật chương "Quá trình phát triển" cho luận văn.

## 6. Quy trình ghi chép (cho khóa luận)
- Mỗi phase: mục mới trong `docs/harness_v1_log.md` — việc làm / bằng chứng / kết quả.
- Spec thay đổi: ghi thêm mục "Thay đổi & lý do" dưới đây, không sửa lịch sử.
- Commit convention: `v2(phaseN): <việc>`; mỗi phase kết thúc bằng tag `v2-pN`.

## 7. Rủi ro & dự phòng
- Phạm vi lớn (viết lại toàn website) → phase nhỏ, mỗi phase chạy được độc lập;
  nếu gấp, P4 (AI) có thể kéo lên sau P1 vì chỉ cần auth + DB.
- Xung đột cổng 8000 với KAgent/Testcase API → backend v2 chọn cổng riêng (đề xuất :8084),
  chỉ *gọi ra* :8000 khi Testcase API chạy.
- Ollama chưa bật → assistant trả 503 + UI "AI chưa sẵn sàng"; các tính năng judge không phụ thuộc.
- Judge sandbox: tuyệt đối giữ hướng testgen runner, không tự viết sandbox mới.

## 8. Thay đổi & lý do
- 2026-10-25: dự thảo 1 (port KAgent sang sidecar :8082) → dự thảo 2 (viết lại toàn bộ
  từ đầu) theo quyết định của tác giả: KAgent chỉ là phép thử.

## 9. Câu hỏi chờ phê duyệt
- **[Q1] Stack**: đề xuất **FastAPI (Python) + Next.js** — chính là tổ hợp đã được
  chứng minh chạy ổn trên máy này qua phép thử KAgent (agent runtime là thư viện Python);
  phương án 2: Node/TS toàn bộ như hiện tại (agent runtime Python vẫn phải chạy riêng).
- **[Q2] Phạm vi v1.0**: đề xuất làm đủ **P1→P6** (judge + testgen + AI); nếu cần gấp
  demo AI thì đổi thứ tự P4 lên trước P2–P3.
- **[Q3] DB**: đề xuất **Postgres thật** (hiện tại lưu trong bộ nhớ — mất dữ liệu khi restart).
- **[Q4] Bố trí repo**: viết lại trong repo KtoxzJudge, nhánh `harness_v1` (cấu trúc mới
  thay thế cấu trúc cũ bên trong nhánh này, `main` giữ nguyên hiện状 để đối chiếu).
