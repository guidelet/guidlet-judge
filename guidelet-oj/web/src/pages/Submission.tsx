import { CodeQuality, SubmissionDiagnosis, SubmissionFeedback } from "../components/SubmissionFeedback";
import { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import Editor from "@monaco-editor/react";
import { api, Submission, LANGS, VERDICT_VI, ago } from "../api";
import { useApp, NeedLogin } from "../App";

export default function SubmissionPage() {
  const { id = "" } = useParams(); const { me } = useApp();
  const [s, setS] = useState<Submission | null>(null); const [err, setErr] = useState("");
  useEffect(() => {
    if (!me) return;
    let stop = false;
    let polling = false;
    let timer: ReturnType<typeof setTimeout>;
    setS(null); setErr("");
    const load = async () => {
      try {
        const next = await api<Submission>(`/api/submissions/${id}`);
        if (stop) return;
        setS(next);
        polling = next.status === "queued" || next.status === "judging" || next.feedback?.status === "pending";
        if (polling) {
          timer = setTimeout(load, 1500);
        }
      } catch (e: any) {
        if (stop) return;
        if (polling) timer = setTimeout(load, 1500);
        else setErr(e.message);
      }
    };
    load();
    return () => { stop = true; clearTimeout(timer); };
  }, [id, me]);
  if (!me) return <div className="page"><NeedLogin what="xem bài nộp" /></div>;
  if (err) return <div className="page empty">{err}</div>;
  if (!s) return <div className="page empty">Đang tải…</div>;
  const dark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
  return (
    <div className="page">
      <div style={{ display: "flex", alignItems: "center", gap: 14, marginBottom: 14, flexWrap: "wrap" }}>
        <span className={"v big " + (s.verdict || "")}>{s.verdict || "…"}</span>
        <div><h1 style={{ fontSize: 20 }}>{s.verdict ? VERDICT_VI[s.verdict] : "Đang chấm"} · {s.passed} / {s.total} test</h1>
          <div className="muted small">#{s.id} · <Link to={`/bai/${s.problem_slug}`}>{s.problem_slug} {s.problem_title}</Link> · {LANGS[s.language]?.label} · {ago(s.created_at)}</div></div>
        <Link className="btn primary" style={{ marginLeft: "auto" }} to={`/bai/${s.problem_slug}`}>Mở trang làm bài và hỏi trợ lý</Link>
      </div>
      {s.compile_error && <pre className="out" style={{ marginBottom: 14 }}>{s.compile_error}</pre>}
      {s.error && <p className="err">Lỗi hệ thống khi chấm: {s.error}</p>}
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) minmax(0,1.2fr)", gap: 16 }} className="subgrid">
        <div><div className="tbl"><table className="t"><thead><tr><th>Test</th><th>Kết quả</th><th>Thời gian</th><th>Bộ nhớ</th></tr></thead><tbody>
          {(s.results || []).map(r => <tr key={r.test} style={r.verdict !== "AC" ? { background: "var(--bad-soft)" } : {}}><td className="n">{r.test}</td>
            <td><span className={"v " + r.verdict}>{r.verdict}</span></td><td className="n">{r.ms} ms</td><td className="n">{(r.kb / 1024).toFixed(1)} MB</td></tr>)}
          {s.results && s.results.length < s.total && <tr><td colSpan={4} className="small muted">{s.total - s.results.length} test còn lại không chạy vì đã có test sai</td></tr>}
        </tbody></table>
        <p className="small muted">Thời gian gồm khoảng 0,3 s khởi động sandbox mỗi test.</p></div>
          <SubmissionFeedback submission={s} />
          {s.diagnosis && <div className="card"><SubmissionDiagnosis diagnosis={s.diagnosis} knowledge={s.knowledge} /></div>}
          {s.quality && <div className="card"><CodeQuality quality={s.quality} /></div>}
        </div>
        <div className="card" style={{ padding: 0, overflow: "hidden", height: 520 }}>
          <Editor height="100%" language={LANGS[s.language]?.monaco} value={s.source} theme={dark ? "vs-dark" : "light"} options={{ readOnly: true, minimap: { enabled: false }, fontSize: 13 }} />
        </div>
      </div>
    </div>
  );
}
