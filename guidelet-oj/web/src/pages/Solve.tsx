import { useEffect, useRef, useState } from "react";
import { useParams, Link, useNavigate, useSearchParams } from "react-router-dom";
import Editor from "@monaco-editor/react";
import { api, Problem, Submission, LANGS, VERDICT_VI, diffClass, Brief } from "../api";
import { Md } from "../md";
import { useApp, tagVi } from "../App";
import Layout4 from "../components/Layout4";
import Assistant from "../components/Assistant";
import { improvementEvidence } from "../components/SubmissionFeedback";
import { Loading } from "../components/Brand";

type RunRes = { compile_error?: string; results: { id: string; verdict: string; stdout: string; stderr: string; ms: number; input?: string; expected?: string }[] };
const ls = { get: (k: string) => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k: string, v: string) => { try { localStorage.setItem(k, v); } catch {} } };
import { useDark } from "../theme";

export default function Solve() {
  const { slug = "" } = useParams(); const { me, tags } = useApp(); const nav = useNavigate(); const darkOn = useDark();
  const [sp] = useSearchParams(); const contest = sp.get("contest");
  const [p, setP] = useState<Problem | null>(null); const [err, setErr] = useState("");
  const [lang, setLang] = useState(() => ls.get("oj.lang") || "cpp17");
  const [code, setCode] = useState(""); const codeRef = useRef(""); codeRef.current = code;
  const [tab, setTab] = useState<"stmt" | "hints" | "subs" | "similar">("stmt");
  const [ttab, setTtab] = useState<"samples" | "custom" | "result">("samples");
  const [stdin, setStdin] = useState(""); const [run, setRun] = useState<RunRes | null>(null); const [running, setRunning] = useState(false);
  const [sub, setSub] = useState<Submission | null>(null); const [subs, setSubs] = useState<Submission[]>([]);
  const [showTags, setShowTags] = useState(false); const [vi, setVi] = useState(true);
  const [ask, setAsk] = useState<string | null>(null); const [similar, setSimilar] = useState<Record<string, Brief[]> | null>(null);
  const [openRequest, requestDrawer] = useState(0);

  // trang làm bài chiếm đúng một màn hình: khoá cuộn trang, từng khung tự cuộn
  useEffect(() => { document.documentElement.classList.add("lockscroll"); window.scrollTo(0, 0); return () => document.documentElement.classList.remove("lockscroll"); }, []);
  useEffect(() => { setP(null); api<Problem>(`/api/problems/${slug}`).then(x => { setP(x); setVi(!!x.statement.vi); }).catch(e => setErr(e.message)); }, [slug, me]);
  useEffect(() => {  // đề mới tạo: tự cập nhật khi bộ test dựng xong
    if (!p || p.build === "ready") return;
    const t = setInterval(() => api<Problem>(`/api/problems/${slug}`).then(x => { if (x.build !== p.build || x.status_note !== p.status_note) setP(x); }).catch(() => {}), 5000);
    return () => clearInterval(t);
  }, [p?.build, p?.status_note]);
  useEffect(() => { const k = `oj.code.${slug}.${lang}`; setCode(ls.get(k) ?? LANGS[lang].tpl); ls.set("oj.lang", lang); }, [slug, lang]);
  useEffect(() => { const t = setTimeout(() => ls.set(`oj.code.${slug}.${lang}`, code), 400); return () => clearTimeout(t); }, [code]);
  const loadSubs = () => me && api<Submission[]>(`/api/submissions?problem=${slug}`).then(setSubs).catch(() => {});
  useEffect(() => { loadSubs(); }, [slug, me]);
  useEffect(() => { if (tab === "similar" && !similar) api(`/api/problems/${slug}/similar`).then(setSimilar).catch(() => {}); }, [tab]);
  useEffect(() => {
    if (!sub?.id || sub.status === "error" || (sub.status === "done" && sub.feedback?.status !== "pending")) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next = await api<Submission>(`/api/submissions/${sub.id}`);
        if (stopped) return;
        setSub(next);
        if (next.status !== sub.status && (next.status === "done" || next.status === "error")) loadSubs();
        if (next.status === "error" || (next.status === "done" && next.feedback?.status !== "pending")) return;
      } catch {
        if (stopped) return;
      }
      timer = setTimeout(poll, sub.status === "done" ? 1500 : 700);
    };
    timer = setTimeout(poll, sub.status === "done" ? 1500 : 700);
    return () => { stopped = true; clearTimeout(timer); };
  }, [sub?.id, sub?.status, sub?.feedback?.status]);

  if (err) return <div className="page empty">{err} · <Link to="/bai-tap">Về danh sách bài</Link></div>;
  if (!p) return <Loading label="Đang tải đề" />;
  const st = (vi ? p.statement.vi : p.statement.en) || p.statement.en || p.statement.vi!;
  const needLogin = () => { if (!me) { nav("/dang-nhap"); return true; } return false; };
  const doRun = async (custom: boolean) => {
    if (needLogin()) return; setRunning(true); setTtab(custom ? "custom" : "samples"); setRun(null);
    try {
      const response = await api<RunRes>(`/api/problems/${slug}/run`, { method: "POST", json: { language: lang, source: code, stdin: custom ? stdin : null } });
      setRun({ ...response, results: response.results.map(result => ({
        ...result, input: custom ? stdin : p.samples[+result.id]?.input,
        expected: custom ? undefined : p.samples[+result.id]?.output,
      })) });
    }
    catch (e: any) { setRun({ compile_error: e.message, results: [] }); } finally { setRunning(false); }
  };
  const doSubmit = async () => {
    if (needLogin()) return; setTtab("result");
    if (!code.trim()) {
      setSub({ status: "error", error: "Chưa có mã để nộp. Hãy viết mã vào trình soạn thảo trước." } as any);
      return;
    }
    try { setSub(await api<Submission>(contest ? `/api/contests/${contest}/submit/${slug}` : `/api/problems/${slug}/submit`, { method: "POST", json: { language: lang, source: code } })); }
    catch (e: any) { setSub({ status: "error", error: e.message } as any); }
  };
  const tagsHidden = p.status !== "ac" && !showTags;
  const firstBad = sub?.results?.find(r => r.verdict !== "AC");
  const quality = sub?.quality;
  const improvementCount = improvementEvidence(quality).length;
  const hasLowLevel = quality && [quality.B1, quality.B2, quality.B3].some(({ level }) => level === 1 || level === 2);

  return (
    <div className="ws-wrap">
      <Layout4 question={ask} openRequest={openRequest}
        feedbackSubmissionId={sub?.problem_slug === slug && sub.status === "done" && sub.verdict && (sub.verdict !== "AC" || hasLowLevel) ? sub.id : undefined}
        renderChat={(closeControl, open) => <Assistant key={slug} slug={slug} closeControl={closeControl} open={open} getCode={() => codeRef.current} language={lang} isOwner={p.is_owner} ask={ask} onAsked={() => setAsk(null)} loggedIn={!!me} submission={sub?.problem_slug === slug ? sub : null} />}
        panels={{
        stmt: <>
          <div className="ph"><div className="tabs">
            <button className={tab === "stmt" ? "on" : ""} onClick={() => setTab("stmt")}>Đề bài</button>
            <button className={tab === "subs" ? "on" : ""} onClick={() => setTab("subs")}>Bài nộp<em>{subs.length}</em></button>
            <button className={tab === "similar" ? "on" : ""} onClick={() => setTab("similar")}>Tương tự</button></div></div>
          <div className="pc">
            {tab === "stmt" && <div className="sbody">
              {contest && <div className="banner info">Đang làm trong cuộc thi <Link to={`/cuoc-thi/${contest}`}><b>{contest}</b></Link>. Bài nộp ở trang này được tính vào bảng xếp hạng khi cuộc thi đang diễn ra.</div>}
              <h1 className="ptitle">{p.slug} · {vi ? p.title : p.title_en || p.title}</h1>
              <div className="lims"><span>⏱ {p.time_limit_ms / 1000} giây</span><span>▦ {p.memory_limit_mb} MB</span>
                <span className={"df " + diffClass(p.rating)}>{p.rating || "?"}</span>
                {tagsHidden ? <button className="lnk" onClick={() => setShowTags(true)}>Hiện chủ đề</button> : p.tags.map(t => <span key={t} className="tagchip">{tagVi(tags, t)}</span>)}
                {p.statement.vi && p.statement.en && <button className="lnk" onClick={() => setVi(!vi)}>{vi ? "English" : "Tiếng Việt"}</button>}</div>
              {p.build !== "ready" && <div className="banner">{p.build === "building" ? "⏳ " : ""}{p.status_note || "Đề chưa có bộ test."}{p.build === "building" && " Trang sẽ tự cập nhật; trong lúc chờ bạn vẫn chạy thử được với ví dụ."}
                {p.build === "building" && <BuildBar slug={slug} />}
                {p.build === "draft" && (p.is_owner || me?.role === "ADMIN") && <button className="btn" style={{ marginLeft: 10 }} onClick={() => {
                  const url = p.is_owner ? `/api/my-problems/${slug}/rebuild` : `/api/admin/problems/${slug}/rebuild`;
                  api(url, { method: "POST" }).then(() => setP({ ...p, build: "building", status_note: "Đang sinh lại bộ test bằng testgen (3–8 phút)." })).catch(x => alert(x.message));
                }}>Sinh lại test</button>}</div>}
              <Md text={st.legend} />
              <div className="sh">Dữ liệu vào</div><Md text={st.input} />
              <div className="sh">Kết quả</div><Md text={st.output} />
              {p.samples.map((s, i) => <div className="samples" key={i}>
                <div><div className="slab">Ví dụ {i + 1} · vào <button onClick={() => navigator.clipboard?.writeText(s.input).catch(() => {})}>Sao chép</button></div><pre>{s.input}</pre></div>
                <div><div className="slab">ra <button onClick={() => navigator.clipboard?.writeText(s.output).catch(() => {})}>Sao chép</button></div><pre>{s.output}</pre></div></div>)}
              {st.note && <><div className="sh">Ghi chú</div><Md text={st.note} /></>}
              <div className="srcnote">{p.source_note}{p.source_url && <> · <a href={p.source_url} target="_blank" rel="noreferrer">đề gốc</a></>}{p.license && ` · ${p.license}`}{vi && p.source_kind === "bank" && " · bản dịch tự động"}</div>
            </div>}
            {tab === "subs" && <div className="sbody">{!me ? <p className="muted">Đăng nhập để xem bài nộp.</p> : !subs.length ? <p className="muted">Chưa có bài nộp.</p> :
              <table className="t"><thead><tr><th>Kết quả</th><th>Test</th><th>Ngôn ngữ</th><th>Thời gian</th><th></th></tr></thead><tbody>
                {subs.map(s => <tr key={s.id} className="click" onClick={() => nav(`/bai-nop/${s.id}`)}><td><span className={"v " + (s.verdict || "")}>{s.verdict || "…"}</span></td>
                  <td className="n">{s.passed}/{s.total}</td><td className="small">{LANGS[s.language]?.label || s.language}</td><td className="n small">{s.max_ms} ms</td>
                  <td className="small muted">{new Date(s.created_at * 1000).toLocaleTimeString("vi-VN")}</td></tr>)}</tbody></table>}</div>}
            {tab === "similar" && <div className="sbody">{!similar ? <p className="muted">Đang tìm…</p> :
              ([["easier", "Dễ hơn, cùng ý tưởng"], ["same", "Cùng mức"], ["harder", "Khó hơn một bậc"]] as const).map(([k, h]) => <div key={k} style={{ marginBottom: 14 }}>
                <div className="ck" style={{ marginBottom: 4 }}>{h}</div>
                {(similar[k] || []).length ? similar[k].map(q => <Link key={q.slug} className="nx" to={`/bai/${q.slug}`}><span className={"df " + diffClass(q.rating)}>{q.rating}</span>
                  <span>{q.title}<div className="small muted">{tagsHidden ? "giống về cấu trúc" : "chung: " + (q.shared_tags || []).map(t => tagVi(tags, t)).join(", ")}</div></span></Link>)
                  : <p className="small muted">Chưa có đề phù hợp.</p>}</div>)}</div>}
          </div></>,
        code: <>
          <div className="ph ebar">
            <select value={lang} onChange={e => setLang(e.target.value)} aria-label="Ngôn ngữ">{Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select>
            <span className="muted small">Tự lưu nháp</span>
            <button className="btn ghost small" style={{ marginLeft: "auto" }} onClick={() => setCode(LANGS[lang].tpl)}>Mẫu</button></div>
          <div className="pc" style={{ overflow: "hidden" }}>
            <Editor height="100%" language={LANGS[lang].monaco} value={code} onChange={v => setCode(v || "")} theme={darkOn ? "vs-dark" : "light"}
              options={{ fontSize: 13.5, minimap: { enabled: false }, scrollBeyondLastLine: false, automaticLayout: true, tabSize: 4, fontFamily: "JetBrains Mono, monospace" }} />
          </div></>,
        tests: <>
          <div className="ph"><div className="tabs">
            <button className={ttab === "samples" ? "on" : ""} onClick={() => setTtab("samples")}>Test mẫu</button>
            <button className={ttab === "custom" ? "on" : ""} onClick={() => setTtab("custom")}>Test tự tạo</button>
            <button className={ttab === "result" ? "on" : ""} onClick={() => setTtab("result")}>Kết quả</button></div>
            <span style={{ marginLeft: "auto", display: "flex", gap: 6 }}>
              <button className="btn" disabled={running} onClick={() => doRun(ttab === "custom")}>{running ? "Đang chạy…" : "Chạy thử"}</button>
              <button className="btn primary" disabled={p.build !== "ready" || (sub?.status === "queued" || sub?.status === "judging")} onClick={doSubmit}>Nộp bài</button></span></div>
          <div className="pc"><div className="cres">
            {ttab === "custom" && <textarea className="io" value={stdin} onChange={e => setStdin(e.target.value)} placeholder="Nhập input rồi bấm Chạy thử" aria-label="Input tự tạo" />}
            {(ttab === "samples" || ttab === "custom") && (running ? <p className="muted small">Đang chạy trên máy chấm…</p> : run && (run.compile_error ?
              <><span className="v CE">Lỗi biên dịch</span><pre className="out">{run.compile_error}</pre></> :
              run.results.map(r => <div key={r.id}><div className="vline"><span className={"v " + r.verdict}>{r.verdict}</span>
                <b>{ttab === "custom" ? "Test tự tạo" : `Ví dụ ${+r.id + 1}`}</b><span className="r">{r.ms} ms</span></div>
                <table className="t workspace-test-data">
                  <thead><tr><th>Đầu vào</th>{r.expected !== undefined && <th>Kỳ vọng</th>}<th>Code của bạn</th></tr></thead>
                  <tbody><tr><td><pre>{r.input}</pre></td>{r.expected !== undefined && <td><pre>{r.expected}</pre></td>}
                    <td><pre>{r.stdout || "(không in gì)"}</pre></td></tr></tbody>
                </table>{r.stderr && <pre className="out" style={{ color: "var(--bad)" }}>{r.stderr}</pre>}</div>)))}
            {ttab === "samples" && !run && !running && <p className="muted small">Bấm “Chạy thử” để chạy code trên {p.samples.length} ví dụ của đề.</p>}
            {ttab === "result" && (!sub ? <p className="muted small">Bấm “Nộp bài” để chấm trên {p.n_tests} test.</p> :
              sub.status === "error" && !sub.id ? <p className="err">{sub.error}</p> : <>
              <div className="vline">
                <span className={"v " + (sub.verdict || "")}>{sub.verdict || (sub.status === "queued" ? "Đang chờ" : "Đang chấm")}</span>
                <b>{sub.verdict ? (VERDICT_VI[sub.verdict] || sub.verdict) + (firstBad ? ` ở test ${firstBad.test}` : "") : sub.status === "judging" ? `Đang chấm test ${Math.min((sub.results?.length || 0) + 1, sub.total)}` : "…"}</b>
                <span className="r">{sub.passed} / {sub.total} test · {sub.max_ms} ms</span></div>
              <div className="sq">{Array.from({ length: sub.total }, (_, i) => { const r = sub.results?.find(x => x.test === i + 1); const now = !r && !sub.verdict && sub.status === "judging" && i === (sub.results?.length || 0); return <i key={i} className={(r?.verdict || "") + (now ? " cur" : "")} title={r ? `Test ${i + 1}: ${r.verdict} · ${r.ms} ms` : `Test ${i + 1}`} />; })}</div>
              {sub.compile_error && <pre className="out">{sub.compile_error}</pre>}
              {sub.error && <p className="err">Lỗi hệ thống khi chấm: {sub.error}</p>}
              {sub.verdict && sub.verdict !== "AC" && sub.verdict !== "IE" && <div className="aicta"><span>✦</span>
                <span>{sub.verdict === "TLE" ? "Bài chạy quá thời gian. Trợ lý có thể đo độ phức tạp của code." : sub.verdict === "CE" ? "Trợ lý có thể giải thích lỗi biên dịch." : "Trợ lý có thể tìm test nhỏ làm bài sai."}</span>
                <button onClick={() => setAsk(sub.verdict === "TLE" ? "Bài mình bị TLE, vì sao vậy?" : sub.verdict === "CE" ? "Giải thích lỗi biên dịch giúp mình." : `Bài mình bị ${sub.verdict}, tìm giúp mình test làm sai.`)}>Hỏi trợ lý</button></div>}
              {sub.verdict === "AC" && <div className="aicta"><span>✓</span><span>Chính xác! Thử một bài cùng ý tưởng nhưng khó hơn.</span><button onClick={() => setTab("similar")}>Xem bài tương tự</button></div>}
              {sub.verdict === "AC" && improvementCount > 0 && <div className="aicta">
                <span>Có {improvementCount} điểm có thể cải thiện về cách viết code.</span>
                <button aria-label="Xem trong Trợ lý" onClick={() => requestDrawer(value => value + 1)}>Xem trong Trợ lý</button>
              </div>}
              {sub.id && <Link className="small" to={`/bai-nop/${sub.id}`}>Xem chi tiết bài nộp</Link>}</>)}
          </div></div></>,
      }} />
    </div>
  );
}


type BP = { pct: number; stage: string | null; step: string | null; elapsed_s: number | null };
function BuildBar({ slug }: { slug: string }) {
  const [b, setB] = useState<BP | null>(null);
  useEffect(() => {
    let on = true;
    const tick = () => api<BP>(`/api/problems/${slug}/build-progress`).then(x => on && setB(x)).catch(() => {});
    tick(); const t = setInterval(tick, 3000);
    return () => { on = false; clearInterval(t); };
  }, [slug]);
  if (!b) return null;
  const mm = b.elapsed_s != null ? `${Math.floor(b.elapsed_s / 60)}:${String(b.elapsed_s % 60).padStart(2, "0")}` : "";
  return <div className="buildbar">
    <div className="buildbar-track"><div className="buildbar-fill" style={{ width: `${Math.max(3, b.pct)}%` }} /></div>
    <div className="small"><b>{b.pct}%</b> · {b.stage}{b.step ? ` — ${b.step}` : ""}{mm && <span className="muted"> · đã chạy {mm}</span>}</div>
  </div>;
}
