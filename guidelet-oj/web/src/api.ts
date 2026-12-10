export type Me = { id: string; username: string; display_name: string; consent_training: boolean; role: "USER" | "ADMIN"; must_change_password: boolean;
  avatar?: string | null; bio?: string; name_next_change_at: number } | null;
export type Brief = { slug: string; title: string; rating: number | null; tags: string[]; status: "ac" | "tried" | null;
  source_kind: string; visibility: string; build: string; solved_by?: number; ac_rate?: number | null; shared_tags?: string[] };
export type Section = { legend: string; input: string; output: string; note: string };
export type Problem = Brief & { title_en: string; statement: { vi?: Section | null; en?: Section | null }; samples: { input: string; output: string }[];
  time_limit_ms: number; memory_limit_mb: number; n_tests: number; source_note: string; source_url: string; license: string;
  status_note: string; has_reference: boolean; is_owner: boolean };
export type TestRes = { test: number; verdict: string; ms: number; kb: number };
export type HintSource = { served_by: string; label: string; fallback_reason: string | null; latency_s: number | null; approach_stage?: string; explanation_id?: string };
export type LearnerSummary = { level: string; level_name: string; theta: number; theta_sd: number; n_obs: number;
  min_obs: number; confident: boolean; progress_to_next: number | null; source: Record<string, string> };
export type QualityCriterion = { level: 1 | 2 | 3 | 4 | "N/A" | null;
  evidence: { line: number; end?: number; note: string }[]; reason: string; template_lines?: number[] };
export type Quality = { rubric: "v1.5"; B1: QualityCriterion; B2: QualityCriterion; B3: QualityCriterion };
export type Diagnosis = { estimated_level: string; vocab: string; signals: {
  S1: null; S2: string; S3: string; S4: { group: string; pass_band: string | null } | null; S5: number | string | null;
} };
export type Knowledge = { level: string | null; n_defined: number };
export type SubmissionReport = {
  explanation_id?: string;
  verdict: string; passed: number; total: number; first_failed_test: number | null;
  learner: LearnerSummary | null; has_hint: boolean; hint_unavailable: string | null;
  diagnosis?: Diagnosis | null; knowledge?: Knowledge | null; hint?: string | null; quality?: Quality | null; wording?: { tests?: string; learner?: string; next?: string; diagnosis?: string } | null;
};
export type Feedback = { status: "pending" | "ready" | "none" | "error" | "skipped_busy" | "skipped_limit";
  hint: string | null; served_by: string | null; fallback_reason: string | null;
  latency_s: number | null; level: "L1"; created_at: number; report?: SubmissionReport; explanation_id?: string };
export type Submission = {
  xai_enabled?: boolean; id: string; problem_slug: string; problem_title: string; language: string; status: string; verdict: string | null;
  passed: number; total: number; max_ms: number; max_kb: number; created_at: number; results?: TestRes[]; compile_error: string | null;
  error: string | null; source?: string; user?: string; learner?: LearnerSummary | null;
  learner_before?: LearnerSummary | null; feedback?: Feedback | null; quality?: Quality | null; diagnosis?: Diagnosis | null; knowledge?: Knowledge | null };

export class ApiError extends Error { constructor(public status: number, msg: string) { super(msg); } }

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = opts;
  const r = await fetch(path, { credentials: "same-origin", ...rest,
    headers: { ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...(rest.headers || {}) },
    body: json !== undefined ? JSON.stringify(json) : rest.body });
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map((d: any) => d.msg).join("; ") : msg; } catch {}
    throw new ApiError(r.status, msg);
  }
  return r.json();
}

export async function sse(path: string, body: unknown, on: (ev: string, data: any) => void) {
  const r = await fetch(path, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok || !r.body) { let m = r.statusText; try { m = (await r.json()).detail; } catch {} ; on("error", { message: m }); on("done", {}); return; }
  const rd = r.body.getReader(); const dec = new TextDecoder(); let buf = "";
  for (;;) {
    const { done, value } = await rd.read(); if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
      let ev = "message", data = "";
      for (const line of chunk.split("\n")) { if (line.startsWith("event: ")) ev = line.slice(7); else if (line.startsWith("data: ")) data += line.slice(6); }
      if (data) on(ev, JSON.parse(data));
    }
  }
}

export const LANGS: Record<string, { label: string; monaco: string; tpl: string }> = {
  cpp17: { label: "C++17", monaco: "cpp", tpl: "#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n    ios::sync_with_stdio(false);\n    cin.tie(nullptr);\n    \n    return 0;\n}\n" },
  cpp20: { label: "C++20", monaco: "cpp", tpl: "#include <bits/stdc++.h>\nusing namespace std;\n\nint main() {\n    \n}\n" },
  python3: { label: "Python 3", monaco: "python", tpl: "import sys\ninput = sys.stdin.readline\n\n" },
  java: { label: "Java", monaco: "java", tpl: "import java.util.*;\nimport java.io.*;\n\npublic class Main {\n    public static void main(String[] args) throws IOException {\n        \n    }\n}\n" },
  c: { label: "C", monaco: "c", tpl: "#include <stdio.h>\n\nint main(void) {\n    \n    return 0;\n}\n" },
};

export const VERDICT_VI: Record<string, string> = { AC: "Đúng", WA: "Sai kết quả", TLE: "Quá thời gian", MLE: "Quá bộ nhớ", RE: "Lỗi khi chạy",
  CE: "Lỗi biên dịch", IE: "Lỗi hệ thống", OK: "Chạy xong" };

export function diffClass(r: number | null) { if (!r) return "d0"; return r < 1200 ? "d1" : r < 1600 ? "d2" : r < 2000 ? "d3" : "d4"; }
export function ago(t: number) { const s = Date.now() / 1000 - t; if (s < 60) return "vừa xong"; if (s < 3600) return `${Math.floor(s / 60)} phút trước`;
  if (s < 86400) return `${Math.floor(s / 3600)} giờ trước`; return new Date(t * 1000).toLocaleDateString("vi-VN"); }
