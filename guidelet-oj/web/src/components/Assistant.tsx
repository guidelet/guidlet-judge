import { useEffect, useRef, useState } from "react";
import { api, sse, HintSource, Submission, SubmissionReport } from "../api";
import { HintExplanation } from "./HintExplanation";
import { Md } from "../md";
import { AssistantSubmissionReport, HintCredit, loadingHint } from "./SubmissionFeedback";

type Tool = { name: string; status: string; summary?: string; ms?: number };
type Msg = { role: "user" | "assistant"; content: string; tools?: Tool[]; hint_source?: HintSource; submission_report?: string; at?: number; report?: SubmissionReport };
const TOOL_VI: Record<string, string> = { hint_evidence: "Chạy code trên ví dụ", hint_diagnose: "Chẩn đoán lỗi", hint_generate: "Viết gợi ý", hint_fallback: "Chuyển sang trợ lý chung", search_knowledge: "Tra bài giảng", run_code: "Chạy code", compare_with_reference: "So với lời giải đúng", run_samples: "Chạy ví dụ",
  get_last_submission: "Xem bài nộp gần nhất", measure_time: "Đo thời gian", find_similar_problems: "Tìm đề tương tự" };
const HINTS = ["Gợi ý 1", "Gợi ý 2", "Gợi ý 3", "Lời giải"];

export default function Assistant({ slug, closeControl, open, getCode, language, isOwner, ask, onAsked, loggedIn, submission }: {
  slug: string; closeControl: React.ReactNode; open: boolean; getCode: () => string; language: string; isOwner: boolean;
  ask: string | null; onAsked: () => void; loggedIn: boolean; submission: Submission | null }) {
  const [clearedAt, setClearedAt] = useState<number | null>(null);
  const currentSubmission = loggedIn && clearedAt !== null && submission && submission.created_at > clearedAt ? submission : null;
  const reportKey = currentSubmission?.feedback?.report ? currentSubmission.id : undefined;
  const [msgs, setMsgs] = useState<Msg[]>([]); const [live, setLive] = useState<Tool[]>([]);
  const [text, setText] = useState(""); const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<"hoc" | "luyen">("hoc"); const [level, setLevel] = useState(0);
  const [xaiEnabled, setXaiEnabled] = useState(false);
  const [loading, setLoading] = useState(false);
  const lastLoadedReport = useRef<string>();
  const generation = useRef(0);
  const [clearing, setClearing] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!loggedIn) return;
    let active = true;
    const revision = generation.current;
    api(`/api/problems/${slug}/assistant`).then(t => {
      if (active && revision === generation.current) {
        setXaiEnabled(!!t.xai_enabled);
        setMsgs(t.messages); setLevel(t.hint_level); setLoading(t.m3_loading); setClearedAt(t.cleared_at ?? 0);
      }
    }).catch(() => {});
    return () => { active = false; lastLoadedReport.current = undefined; };
  }, [slug, loggedIn]);
  useEffect(() => {
    if (!loggedIn || busy || clearing || !reportKey || lastLoadedReport.current === reportKey) return;
    let active = true;
    const revision = generation.current;
    api(`/api/problems/${slug}/assistant`).then(t => {
      if (!active || revision !== generation.current) return;
      setXaiEnabled(!!t.xai_enabled);
      if ((t.cleared_at ?? 0) > (clearedAt ?? 0)) {
        setClearedAt(t.cleared_at);
        setMsgs(t.messages);
        setLevel(t.hint_level);
        return;
      }
      const report = (t.messages as Msg[]).find(m => m.submission_report === reportKey);
      if (report) setMsgs(messages => [...messages.filter(m => m.submission_report !== reportKey), report]);
      lastLoadedReport.current = reportKey;
    }).catch(() => {});
    return () => { active = false; };
  }, [reportKey, loggedIn, busy, slug, clearing, clearedAt]);
  useEffect(() => {
    if (!loggedIn || isOwner || !loading) return;
    let stop = false;
    const timer = setInterval(() => {
      api("/api/hint-status").then(t => { if (!stop) setLoading(t.m3_loading); }).catch(() => {});
    }, 10000);
    return () => { stop = true; clearInterval(timer); };
  }, [loggedIn, isOwner, loading]);
  useEffect(() => { if (open) end.current?.scrollIntoView({ block: "end" }); }, [open, msgs, live, submission?.id, submission?.status, reportKey]);
  useEffect(() => { if (open && ask && !busy && !clearing) { send(ask); onAsked(); } }, [open, ask, busy, clearing]);

  const send = async (m: string, lvl = level, hintRequest = false) => {
    if (!m.trim() || busy || clearing) return;
    const revision = generation.current;
    const askedAt = Date.now() / 1000;
    setMsgs(x => [...x, { role: "user", content: m, at: askedAt }]); setText(""); setBusy(true); setLive([]);
    const tools: Tool[] = [];
    let source: HintSource | undefined;
    await sse(`/api/problems/${slug}/assistant`, { message: m, code: getCode(), language, mode: isOwner ? "tac_gia" : mode, hint_level: lvl, hint_request: hintRequest }, (ev, d) => {
      if (revision !== generation.current) return;
      if (ev === "tool") {
        if (d.status === "started") tools.push({ name: d.name, status: "running" });
        else { const t = [...tools].reverse().find(x => x.name === d.name && x.status === "running"); if (t) { t.status = "done"; t.summary = d.summary; t.ms = d.ms; } }
        setLive([...tools]);
      } else if (ev === "hint_status") setLoading(d.m3_loading);
      else if (ev === "hint_source") { source = d; setLoading(d.fallback_reason === "m2_not_ready"); if (d.explanation_id) setXaiEnabled(true); }
      else if (ev === "message") {
        setMsgs(x => [...x, { role: "assistant", content: d.content, tools: [...tools], hint_source: source, at: Date.now() / 1000 }]);
        if (typeof d.hint_level === "number") setLevel(previous => Math.max(previous, d.hint_level));
      }
      else if (ev === "error") setMsgs(x => [...x, { role: "assistant", content: "⚠️ " + d.message, at: Date.now() / 1000 }]);
      else if (ev === "done") { setBusy(false); setLive([]); }
    });
    if (revision === generation.current) setBusy(false);
  };
  const hint = (i: number) => { const lv = i + 1; setLevel(Math.max(level, lv));
    send(i === 3 ? "Cho mình xem lời giải đầy đủ của bài này." : `Cho mình ${HINTS[i].toLowerCase()} (gợi ý bậc ${lv}, chưa lộ lời giải).`, Math.max(level, lv), i < 3); };
  const clear = async () => {
    setClearing(true);
    try {
      const result = await api<{ cleared_at: number }>(`/api/problems/${slug}/assistant`, { method: "DELETE" });
      generation.current++;
      lastLoadedReport.current = undefined;
      setClearedAt(result.cleared_at);
      setMsgs([]); setLevel(0); setLive([]); setBusy(false); setLoading(false);
    } catch (error) {
      setMsgs(previous => [...previous, { role: "assistant", content: `⚠️ ${(error as Error).message}`, at: Date.now() / 1000 }]);
    } finally {
      setClearing(false);
    }
  };

  let messages = msgs;
  if (currentSubmission?.status === "done" && currentSubmission.verdict && !msgs.some(m => m.submission_report === currentSubmission.id)) {
    const submission = currentSubmission;
    const verdict = currentSubmission.verdict;
    const { passed, total, learner, quality, diagnosis, knowledge, feedback } = submission;
    messages = [...msgs, {
      role: "assistant", content: "", submission_report: submission.id, at: submission.created_at,
      report: {
        verdict, passed, total, first_failed_test: null, learner: learner ?? null, quality, diagnosis, knowledge,
        has_hint: !!feedback?.hint, hint_unavailable: null, ...feedback?.report, hint: feedback?.hint,
      },
    }];
  }

  messages = [...messages].sort((a, b) => (a.at ?? 0) - (b.at ?? 0));

  return (<>
    <div className="ph"><b style={{ color: "var(--accent)", whiteSpace: "nowrap" }}>✦ Trợ lý</b>
      {!isOwner && <div className="mode" role="group" aria-label="Chế độ">
        <button className={mode === "hoc" ? "on" : ""} onClick={() => setMode("hoc")} title="Gợi ý theo bậc, không đưa lời giải">Học</button>
        <button className={mode === "luyen" ? "on" : ""} onClick={() => setMode("luyen")} title="Chỉ chỉ ra lỗi, không gợi ý thuật toán">Luyện</button></div>}
      {isOwner && <span className="small muted">chế độ tác giả</span>}
      <span style={{ marginLeft: "auto" }} />
      {loggedIn && messages.length > 0 && <button className="btn ghost small" disabled={clearing} onClick={clear}>Xoá hội thoại</button>}
      {closeControl}
    </div>
    <div className="pc"><div className="chat">
      {!loggedIn && <div className="msg assistant">Đăng nhập để hỏi trợ lý.</div>}
      {loggedIn && !messages.length && <div className="msg assistant">
        Mình có thể chạy code của bạn, tìm test làm bài sai, ước lượng độ phức tạp và gợi ý từng bậc. Mình không đưa lời giải trừ khi bạn mở “Lời giải”.</div>}
      {messages.map((m, i) => m.role === "user" ? <div key={i} className="msg user">{m.content}</div> :
        <div key={m.submission_report || i} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          {!!m.tools?.length && <div className="tools">{m.tools.map((t, j) => <div key={j}><span className="ok">✓</span>{TOOL_VI[t.name] || t.name}{t.summary ? ` · ${t.summary}` : ""}</div>)}</div>}
          <div className={m.report ? "msg assistant workspace-feedback" : "msg assistant"}>{m.report ? <AssistantSubmissionReport xaiEnabled={xaiEnabled} report={m.report} at={m.submission_report === submission?.id ? submission?.created_at ?? m.at : m.at} /> : <Md text={m.content} />}{m.hint_source && <HintCredit source={m.hint_source} />}{xaiEnabled && (m.hint_source?.explanation_id || (m.hint_source?.served_by.startsWith("m2:") && !m.hint_source.fallback_reason)) && <HintExplanation id={m.hint_source.explanation_id} />}</div></div>)}
      {busy && <div className="tools">{live.length ? live.map((t, j) => <div key={j}><span className={t.status === "done" ? "ok" : "run"}>{t.status === "done" ? "✓" : "◌"}</span>{TOOL_VI[t.name] || t.name}{t.summary ? ` · ${t.summary}` : "…"}</div>) : <div><span className="run">◌</span>Đang suy nghĩ…</div>}</div>}
      {loggedIn && !isOwner && mode === "hoc" && loading && <p className="small muted" role="status">{loadingHint}</p>}
      {loggedIn && !messages.length && <div className="quick">
        {["Vì sao bài mình sai?", "Code mình có bị chậm không?", "Giải thích đề giúp mình", "Gợi ý bài tương tự"].map(q => <button key={q} onClick={() => send(q)} disabled={busy}>{q}</button>)}</div>}
      <div ref={end} />
    </div></div>
    {loggedIn && <div className="workspace-assistant-footer">
      {!isOwner && mode === "hoc" && <div className="hints" role="group" aria-label="Hướng giải">
        {HINTS.map((label, index) => {
          const locked = index === 3 && level < 4;
          return <button key={label} type="button" className={level > index ? "done" : ""} disabled={busy}
            aria-label={locked ? "Lời giải đang khóa" : undefined} onClick={() => hint(index)}>
            {index < 3 ? `Hướng giải ${index + 1}` : label}{locked && <span aria-hidden="true"> 🔒</span>}
          </button>;
        })}
      </div>}
      <form className="compose" onSubmit={e => { e.preventDefault(); send(text); }}>
      <textarea value={text} onChange={e => setText(e.target.value)} placeholder="Hỏi trợ lý…" aria-label="Câu hỏi cho trợ lý"
        onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }} rows={1} />
      <button className="btn primary" disabled={busy || !text.trim()}>Gửi</button></form>
    </div>}
  </>);
}
