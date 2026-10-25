# Báo cáo định hướng dự án KtoxzJudge

> Ngày nghiên cứu: 14/08/2026  
> Phạm vi: hệ thống chấm mã nguồn Python/C++, website quản trị bài toán và nộp bài, LLM placeholder.

## 1. Kết luận điều hành

KtoxzJudge nên bắt đầu như một **online judge luyện tập**, không phải một nền tảng thi đấu hoàn chỉnh. Luồng nghiệp vụ duy nhất cần làm thật tốt ở MVP là:

1. Quản trị viên tạo bài toán và tải các testcase ẩn.
2. Người dùng chọn Python hoặc C++, gửi mã nguồn.
3. Platform ghi nhận submission và tạo job chấm.
4. Judge worker biên dịch/kiểm tra cú pháp một lần, chạy độc lập trên từng testcase trong sandbox.
5. Website cập nhật tiến độ và trả verdict, thời gian, bộ nhớ của từng testcase; dữ liệu testcase ẩn không được lộ.

Kiến trúc đề xuất có đúng ba business service:

- **Platform service**: API, giao diện web tĩnh, CRUD bài toán, submission và kết quả.
- **Judge service**: các worker Linux có thể nhân bản ngang, chỉ hỗ trợ CPython và GNU C++ ở MVP.
- **LLM service**: hợp đồng API ổn định nhưng trả `NOT_IMPLEMENTED`/`DISABLED` cho đến khi có nghiệp vụ rõ ràng.

PostgreSQL và kho object S3-compatible là hạ tầng dùng chung, không tính là business service. MVP chưa cần Kafka, Kubernetes, microservice service mesh hay hệ thống contest/rating.

Quyết định quan trọng nhất: **không chạy code người dùng trực tiếp trên host và không xem một container mặc định là đủ an toàn**. Cả bước compile lẫn run đều phải không có mạng, bị giới hạn CPU/RAM/PID/output, dùng filesystem tạm và một runtime sandbox như gVisor; public launch phải có security review.

## 2. Bài học nghiệp vụ từ các nền tảng tham chiếu

### 2.1. Codeforces

Codeforces tách pretest trong contest và system test sau contest. Mỗi bài có time/memory limit; từng test được chạy tuần tự, chương trình phải thoát mã 0, không vượt tài nguyên và output phải qua checker. Hệ thống thường trả test đầu tiên thất bại. Đây là mô hình tốt cho thi đấu nhưng pretest, hacking, scoring giảm theo thời gian và system testing chưa cần cho MVP.

Polygon cho thấy vòng đời bài toán trưởng thành gồm statement, generator, validator, model solution, checker, test group và dependency giữa group. KtoxzJudge chỉ nên lấy ba ý ngay từ đầu: **problem revision**, **checker có thể cấu hình**, và **test group/subtask có chỗ trong schema**, dù UI tính điểm theo subtask có thể làm sau.

Nguồn: [Codeforces Contest Rules](https://codeforces.com/blog/entry/4088), [Polygon](https://polygon.codeforces.com/), [Polygon test groups and points](https://codeforces.com/topic/60217/en2).

### 2.2. VNOJ / DMOJ

VNOJ công khai rằng nền tảng dựa trên DMOJ. Nghiệp vụ đáng học là giới hạn ngôn ngữ theo bài, điểm/subtask, custom checker và judge backend tách khỏi website. DMOJ judge hỗ trợ bài IO, interactive, signature-graded, generator và custom validator; sandbox chạy trên Linux/FreeBSD và hỗ trợ seccomp. Điều này xác nhận tách Platform/Judge là hướng đúng.

KtoxzJudge không nên fork toàn bộ DMOJ ngay: phạm vi DMOJ lớn hơn rất nhiều, chi phí vận hành/hiểu code cao và cần đánh giá nghĩa vụ giấy phép AGPL. DMOJ vẫn là phương án thay thế tốt nếu mục tiêu đổi thành “ra production giàu tính năng thật nhanh” thay vì “xây core nhỏ, dễ làm chủ”.

Nguồn: [VNOJ FAQ](https://oj.vnoi.info/faq/), [VNOJ custom checkers](https://oj.vnoi.info/custom_checkers/), [DMOJ judge-server](https://github.com/DMOJ/judge-server), [DMOJ online-judge](https://github.com/DMOJ/online-judge).

### 2.3. AtCoder

AtCoder có tập verdict rõ ràng: `WJ`, `CE`, `MLE`, `TLE`, `RE`, `OLE`, `IE`, `WA`, `AC`, và trạng thái chờ rejudge. `AC` chỉ có khi qua toàn bộ testcase. Bài học cần lấy là state machine minh bạch, có `OLE` riêng, và giữ khả năng rejudge khi test hoặc checker thay đổi.

Nguồn: [AtCoder practice judge status](https://atcoder.jp/contests/practice/?lang=en), [AtCoder glossary](https://atcoder.jp/contests/arc223/glossary?lang=en).

### 2.4. LeetCode

LeetCode phân biệt rõ `Run Code` trên testcase ví dụ/tự nhập và `Submit` trên toàn bộ system tests. UX này rất tốt cho học tập. Tuy nhiên LeetCode thường nhận một method/function theo signature và dùng harness riêng, khác contract stdin/stdout của scope hiện tại.

MVP nên có hai hành động:

- **Run custom test**: người dùng tự cung cấp stdin, kết quả không tính là submission chính thức và có rate limit chặt.
- **Submit**: chấm trên toàn bộ testcase ẩn của problem revision.

Function harness kiểu LeetCode để giai đoạn sau vì cần schema kiểu dữ liệu, serializer, code wrapper riêng cho từng ngôn ngữ và thông báo lỗi phức tạp hơn.

Nguồn: [LeetCode Start your Coding Practice](https://support.leetcode.com/hc/en-us/articles/360012016874-Start-your-Coding-Practice), [LeetCode create test cases](https://support.leetcode.com/hc/en-us/articles/32442719377939-How-to-create-test-cases-on-LeetCode).

## 3. Phạm vi MVP và ngoài phạm vi

### MVP bắt buộc

- CRUD bài toán theo ID ổn định: tiêu đề, statement Markdown, input/output, constraints, ví dụ, time limit, memory limit, ngôn ngữ cho phép.
- CRUD testcase ẩn: input, expected output, thứ tự, trọng số/group dự phòng.
- Hai language profile: CPython 3 và GNU C++20.
- Submit source, theo dõi trạng thái, xem kết quả từng testcase.
- Default token checker và exact-text checker.
- Các verdict: `QUEUED`, `COMPILING`, `RUNNING`, `AC`, `WA`, `TLE`, `MLE`, `RE`, `CE`, `OLE`, `IE`, `CANCELLED`.
- Lưu source, compile log đã cắt ngắn, thời gian và peak memory.
- Rejudge một submission hoặc toàn bộ submission của một problem revision.
- Xác thực tối thiểu: admin quản lý bài; user nộp và xem bài của mình.
- Audit log cho thao tác thay đổi đề/test.

### Chưa làm ở MVP

- Contest, scoreboard, rating, penalty, freeze bảng điểm.
- Hacking/pretest/system test kiểu Codeforces.
- Interactive problem, output-only, function/signature grading.
- Generator/validator bằng code của problem setter.
- Custom checker do admin upload và chạy tùy ý.
- Plagiarism detection.
- Mobile app, social feature, editorial workflow.
- LLM đọc testcase ẩn hoặc tự quyết định verdict.

## 4. Kiến trúc đề xuất

```mermaid
flowchart LR
    U["Browser"] --> P["Platform service\nWeb + REST + SSE"]
    P --> DB[("PostgreSQL\nmetadata + jobs + results")]
    P --> OBJ[("S3-compatible object store\nsource + hidden tests + artifacts")]
    J1["Judge worker 1\nLinux sandbox"] --> DB
    JN["Judge worker N\nLinux sandbox"] --> DB
    J1 --> OBJ
    JN --> OBJ
    P -. "sanitized context, future" .-> L["LLM service\nplaceholder"]
```

### 4.1. Platform service

Trách nhiệm:

- Xác thực/phân quyền.
- CRUD problem và test metadata.
- Tạo immutable submission gắn với đúng `problem_revision_id` và `language_profile_id`.
- Trong một transaction: ghi submission và judge job; không để tình trạng có submission nhưng mất job.
- Cung cấp REST API và SSE để cập nhật trạng thái. Polling là fallback.
- Trả kết quả đã lọc theo role; không trả input/expected output của hidden test cho user.
- Serve bundle frontend React/TypeScript để vẫn giữ một deployable “website service”.

### 4.2. Judge service

Judge là worker, không mở public API. N worker cùng claim job trong PostgreSQL bằng lease và `FOR UPDATE SKIP LOCKED`. Cơ chế delivery là at-least-once, vì vậy mọi ghi kết quả phải idempotent theo `(submission_id, attempt_no, testcase_id)`.

Pipeline:

1. Claim job và gia hạn lease định kỳ.
2. Tải source/test manifest bằng object key và kiểm tra SHA-256.
3. Tạo workspace tạm riêng.
4. Compile/check syntax trong compile sandbox.
5. Với từng testcase, tạo run sandbox mới, mount executable/source và input read-only.
6. Thu exit code, signal, wall/CPU time, peak memory, stdout/stderr có giới hạn.
7. Chạy checker ở trusted sandbox/process riêng.
8. Ghi result từng test và trạng thái tổng; xóa workspace.

Judge mặc định chạy hết test để phù hợp yêu cầu “trả về kết quả testcase”. Sau này có thể thêm `stop_on_first_failure` để tiết kiệm tài nguyên trong contest.

### 4.3. LLM service placeholder

Ngay từ đầu chỉ cần:

- `GET /healthz`
- `GET /v1/capabilities` trả `enabled: false`
- `POST /v1/explanations` trả lỗi chuẩn `501 FEATURE_DISABLED`

Platform gọi qua interface nội bộ và feature flag; không import SDK/model trực tiếp vào domain chấm. Khi triển khai thật, LLM chỉ nhận statement, source và **kết quả đã khử dữ liệu ẩn**. LLM có thể giải thích CE/RE/WA hoặc gợi ý học tập, nhưng không được tạo verdict và không được xem expected output/testcase ẩn mặc định.

## 5. Mô hình dữ liệu tối thiểu

| Bảng | Trường chính | Ghi chú |
|---|---|---|
| `users` | id, role, status | `ADMIN`, `USER` |
| `problems` | id, current_revision_id, visibility | Delete mềm; URL dùng ID, không bắt người dùng quản lý slug |
| `problem_revisions` | id, problem_id, version, statement, limits, checker_type | Revision đã publish là bất biến |
| `testcases` | id, revision_id, ordinal, input_key, answer_key, hashes, group, weight | Object data không nằm trực tiếp trong API |
| `language_profiles` | id, code, image_digest, compile/run command, multipliers | Pin bằng image digest |
| `submissions` | id, user_id, revision_id, language_profile_id, source_key/hash, status | Snapshot để tái lập |
| `judge_jobs` | id, submission_id, lease_owner/until, attempt, status | PostgreSQL làm queue ở MVP |
| `test_results` | submission_id, attempt, testcase_id, verdict, time_ms, memory_kb, message | Unique để idempotent |
| `audit_logs` | actor, action, entity, before/after, timestamp | Đặc biệt quan trọng với hidden tests |

Không overwrite testcase của revision đã có submission. Sửa đề/test tạo revision mới. Rejudge phải ghi `attempt_no` mới để vẫn truy vết được kết quả cũ.

## 6. Contract chấm và verdict

### C++

- Tên profile: `cpp20-gcc`.
- Compile tham khảo: `g++ -std=gnu++20 -O2 -pipe -DONLINE_JUDGE main.cpp -o main`.
- Compile timeout và memory limit tách khỏi time/memory limit của bài.
- Chạy executable không có network và không có quyền ghi ngoài tmpfs workspace.

### Python

- Tên profile: `python3-cpython`.
- Syntax check: `python3 -m py_compile main.py` trong sandbox.
- Run: `python3 -I -B main.py`.
- Cho phép cấu hình time multiplier theo language profile và hiển thị rõ cho user; không hard-code rải rác trong worker.

### Quy tắc output

- `token`: mặc định, so sánh chuỗi token, bỏ khác biệt whitespace không có ý nghĩa.
- `exact`: chuẩn hóa line ending CRLF/LF, sau đó so sánh chính xác theo policy.
- Output vượt quota: `OLE`, không tiếp tục giữ dữ liệu trong RAM/disk.
- `stderr` không tham gia checker nhưng được cắt ngắn và trả về khi `RE`/debug; phải loại đường dẫn nội bộ.
- Float checker và trusted custom checker là phase sau.

### Tổng hợp trạng thái submission

- Lỗi compile/syntax: `CE`, không chạy testcase.
- Sandbox/hạ tầng/checker lỗi: `IE`, không được gán nhầm cho user.
- Có testcase fail: verdict tổng là verdict của testcase thất bại đầu tiên theo ordinal, trong khi vẫn có thể lưu kết quả các test đã chạy sau đó.
- Tất cả testcase `AC`: submission `AC`.

## 7. API công khai đề xuất

```text
GET    /api/v1/problems
POST   /api/v1/problems                         # admin
GET    /api/v1/problems/{id}
PATCH  /api/v1/problems/{id}                    # tạo draft/revision
DELETE /api/v1/problems/{id}                    # soft delete
POST   /api/v1/problems/{id}/testcases          # admin, upload
POST   /api/v1/problems/{id}/publish             # admin

POST   /api/v1/submissions
GET    /api/v1/submissions/{id}
GET    /api/v1/submissions/{id}/events           # SSE
POST   /api/v1/submissions/{id}/rejudge          # admin
POST   /api/v1/run                               # custom stdin, rate-limited
```

`POST /submissions` trả `202 Accepted` với `submission_id`, `status: QUEUED` và URL theo dõi. Không giữ HTTP request mở trong thời gian compile/run.

Ví dụ response kết quả user được phép xem:

```json
{
  "id": "sub_01...",
  "status": "WA",
  "language": "cpp20-gcc",
  "problemRevision": 3,
  "tests": [
    {"ordinal": 1, "verdict": "AC", "timeMs": 12, "memoryKb": 2048},
    {"ordinal": 2, "verdict": "WA", "timeMs": 10, "memoryKb": 2048}
  ]
}
```

Response không chứa hidden input, expected output hoặc stdout đầy đủ của hidden test. Admin có endpoint/quyền riêng để chẩn đoán.

## 8. Bảo mật và cô lập

Mã nguồn người dùng là hostile input. Cả compiler và executable đều nằm trong threat model.

Baseline cho mỗi sandbox:

- Linux host riêng cho judge; Platform/DB không chạy chung host production với code người dùng.
- gVisor `runsc` hoặc lớp cô lập tương đương; network `none`.
- Root filesystem read-only; workspace tmpfs có quota; mount tối thiểu và tuyệt đối không mount Docker socket, source repository hay credential.
- UID/GID không đặc quyền, drop capabilities, `no-new-privileges`.
- cgroup v2: CPU, memory, PIDs; rlimit cho file size, open files, stack và process.
- Giới hạn source, compile log, stdout, stderr, tổng artifact và số lần submit.
- Timeout do watchdog bên ngoài sandbox cưỡng chế; kill toàn bộ process tree/cgroup.
- Image được pin digest, quét lỗ hổng và cập nhật có kiểm soát.
- Judge chỉ nhận object key/hash; dùng credential read tối thiểu và đường upload kết quả riêng.
- Không dùng shell interpolation với source, filename hoặc compile option do user cung cấp.

NsJail là lựa chọn tốt cho local/staging nhờ namespaces, cgroups, rlimits và seccomp-bpf. Với public multi-tenant, gVisor tạo thêm lớp application-kernel để giảm tiếp xúc với host kernel, đổi lại có overhead. Cần benchmark CPython và C++ trước khi chốt runtime production.

Nguồn: [NsJail](https://github.com/google/nsjail), [gVisor overview](https://gvisor.dev/docs/), [gVisor security model](https://gvisor.dev/docs/architecture_guide/security/), [gVisor production guide](https://gvisor.dev/docs/user_guide/production/).

## 9. Stack và cấu trúc repository đề xuất

Stack ưu tiên tính đơn giản và ranh giới rõ:

- Platform backend: Go, REST/OpenAPI, PostgreSQL.
- Frontend: React + TypeScript + Vite; build thành static assets và do Platform/Caddy serve.
- Judge worker: Go; runner adapter gọi OCI/gVisor. Go không phải sandbox, chỉ là orchestrator.
- LLM placeholder: Python + FastAPI để thuận lợi khi thêm workflow AI; hiện chưa kéo model dependency.
- Migration: SQL migration versioned.
- Local: Docker Compose cho Platform, PostgreSQL, MinIO và placeholder; judge cần Linux/WSL2 phù hợp.
- Observability: structured logs, Prometheus metrics, OpenTelemetry trace ID xuyên `submission_id`.

```text
KtoxzJudge/
  cmd/
    platform/
    judge-worker/
  internal/
    platform/
    judge/
    sandbox/
    storage/
  web/
  services/
    llm-placeholder/
  api/
    openapi.yaml
  migrations/
  deploy/
    compose/
    images/
  docs/
    adr/
    threat-model.md
```

Hai chương trình Go có thể dùng chung module/thư viện nhưng deploy độc lập. Nếu đội ngũ mạnh TypeScript hơn Go, Platform có thể thay bằng NestJS mà không đổi kiến trúc; Judge vẫn nên giữ một binary nhỏ, dễ audit.

## 10. Lộ trình thực hiện

### Giai đoạn 0 — quyết định và threat model (2–3 ngày)

- Chốt Linux runtime, gVisor/NsJail proof of concept, compiler/interpreter image.
- Viết ADR cho contract stdin/stdout, token checker, revision và verdict precedence.
- Chốt dữ liệu nào user/admin được xem.

**Exit:** chạy được một chương trình “hello world” và một fork bomb/network/file-access test trong sandbox, đều có kết quả đúng theo policy.

### Giai đoạn 1 — Judge vertical slice (5–7 ngày)

- Language profiles Python/C++.
- Compile/run sandbox, resource/output limits.
- Token/exact checker và result schema.
- CLI/local integration tests gồm AC, WA, CE, RE, TLE, MLE, OLE.

**Exit:** một manifest bài toán + source tạo ra deterministic per-test results; không cần website.

### Giai đoạn 2 — Platform MVP (7–10 ngày)

- PostgreSQL schema, object storage, auth/roles.
- CRUD problem/revision/testcase.
- Submission + PostgreSQL job queue + worker lease/idempotency.
- UI editor, submit, SSE/poll status, result table.

**Exit:** admin tạo bài từ web, user nộp Python/C++, xem kết quả từng test end-to-end.

### Giai đoạn 3 — hardening (5–7 ngày)

- Rate limit/quota, retry/lease recovery, rejudge, audit log.
- Load test và malicious corpus.
- Metrics/dashboard/alert; backup/restore test.
- Security review trước public exposure.

**Exit:** worker chết giữa job không làm mất submission; duplicate delivery không tạo duplicate result; host không bị ảnh hưởng bởi abuse corpus.

### Giai đoạn 4 — LLM discovery, chưa mặc định bật

- Chọn đúng use case: giải thích compile/runtime error hoặc gợi ý khái niệm.
- Thiết kế redaction và đánh giá hallucination/data leakage.
- Xây eval set; chỉ bật sau khi đo chất lượng và chi phí.

## 11. Tiêu chí nghiệm thu MVP

- Cùng một source/problem revision/language image cho cùng verdict khi chạy lại trong điều kiện tương đương.
- Không có submission nào bị kẹt vĩnh viễn khi worker restart; job hết lease được worker khác nhận.
- C++ compile một lần cho cả submission, mỗi testcase chạy trong sandbox sạch.
- Python và C++ đều có test tự động cho đủ `AC/WA/CE/RE/TLE/MLE/OLE`.
- Testcase ẩn và expected output không xuất hiện trong public API, log, SSE hoặc LLM request.
- Soft delete bài không phá lịch sử submission.
- Publish revision mới không thay đổi kết quả tái lập của submission cũ.
- Quota CPU/RAM/PID/output được cưỡng chế bằng integration test, không chỉ bằng unit test.
- P95 thời gian từ submit đến bắt đầu chấm được đo; scale worker ngang mà không sửa Platform.

## 12. Rủi ro và quyết định cuối cùng

| Rủi ro | Mức | Giảm thiểu |
|---|---:|---|
| Sandbox escape / host compromise | Rất cao | Host judge riêng, gVisor, no network, least privilege, patching, security review |
| Fork bomb / output bomb / compile bomb | Cao | cgroup/rlimit/PID/output quota, compile quota riêng, watchdog ngoài sandbox |
| Lộ hidden tests qua API/log/LLM | Cao | Role filtering, redaction, object ACL, audit và integration test |
| Job mất hoặc chạy trùng | Cao | Transactional DB queue, lease, at-least-once + idempotency |
| Kết quả thay đổi theo compiler/test | Trung bình | Immutable revision, image digest, source/test hashes, attempt history |
| Microservice quá sớm | Trung bình | Chỉ ba deployable; PostgreSQL queue; chưa Kafka/Kubernetes |
| LLM đưa gợi ý sai/lộ đáp án | Trung bình | Placeholder + feature flag + eval, không tham gia verdict |

### Hướng đi được đề xuất

Xây một **vertical slice end-to-end nhỏ nhưng an toàn**: một bài toán, vài testcase, hai ngôn ngữ, đầy đủ verdict và UI theo dõi. Bắt đầu bằng Judge CLI/sandbox trước website vì đây là phần rủi ro và khó thay đổi nhất. Sau khi vertical slice ổn định mới mở rộng CRUD, rejudge và scale worker.

Không đầu tư contest/rating/LLM trước khi core judge đạt các tiêu chí cô lập, tái lập và idempotency. Đây là ranh giới giúp KtoxzJudge vừa học được nghiệp vụ tốt từ Codeforces/VNOJ/AtCoder/LeetCode, vừa tránh biến MVP thành bản sao thiếu hoàn chỉnh của cả bốn nền tảng.
