import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ago, diffClass, LANGS, Submission } from "../api";
import { useApp } from "../App";
import { Empty, Loading } from "../components/Brand";
import { useList, ListSearch, ListPager } from "../components/List";
import { Md } from "../md";
import Avatar from "../components/Avatar";

type Phase = "upcoming" | "running" | "ended";
export type CBrief = { key: string; name: string; start_at: number; end_at: number; format: "icpc" | "ioi"; phase: Phase;
  participants: number; joined: boolean; is_public: boolean; rated: boolean };
type CProblem = { label: string; slug: string; title: string; points: number; rating: number | null; status: "ac" | "tried" | null };
type CDetail = CBrief & { description: string; now: number; problems: CProblem[]; problems_hidden: boolean };
type Cell = { tries: number; ac: boolean; minute: number | null; score: number } | null;
type Rank = { format: "icpc" | "ioi"; phase: Phase; penalty_minutes: number; problems: { label: string; slug: string; points: number }[];
  rows: { rank: number; username: string; display_name: string; avatar?: string | null; cells: Cell[]; solved?: number; penalty?: number; score?: number; me: boolean }[] };

const PHASE: Record<Phase, string> = { upcoming: "Sắp diễn ra", running: "Đang diễn ra", ended: "Đã kết thúc" };
export const fmtTime = (t: number) => new Date(t * 1000).toLocaleString("vi-VN", { weekday: "short", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
const dur = (s: number) => { s = Math.max(0, Math.floor(s)); const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60), x = s % 60;
  return (d ? `${d} ngày ` : "") + [h, m, x].map(v => String(v).padStart(2, "0")).join(":"); };
const length = (c: CBrief) => { const m = Math.round((c.end_at - c.start_at) / 60); return m >= 60 ? `${Math.floor(m / 60)} giờ${m % 60 ? ` ${m % 60} phút` : ""}` : `${m} phút`; };

function useNow(ms = 1000) { const [t, setT] = useState(Date.now() / 1000); useEffect(() => { const i = setInterval(() => setT(Date.now() / 1000), ms); return () => clearInterval(i); }, []); return t; }

export default function Contests() {
  const { me } = useApp(); const nav = useNavigate();
  const [cs, setCs] = useState<CBrief[] | null>(null); const [err, setErr] = useState("");
  const [tab, setTab] = useState<Phase | "all">("all");
  const now = useNow(1000);
  useEffect(() => { api<CBrief[]>("/api/contests").then(setCs).catch(e => setErr(e.message)); }, [me]);
  const live = (cs || []).map(c => ({ ...c, phase: (now < c.start_at ? "upcoming" : now < c.end_at ? "running" : "ended") as Phase }));
  const running = live.filter(c => c.phase === "running");
  const upcoming = live.filter(c => c.phase === "upcoming").sort((a, b) => a.start_at - b.start_at);
  const list = live.filter(c => tab === "all" || c.phase === tab);
  const l = useList(list, c => `${c.name} ${c.key} ${c.format}`, { key: "contests" });
  return (
    <div className="page">
      <div className="toolbar"><h1 style={{ margin: 0 }}>Cuộc thi</h1>
        {me?.role === "ADMIN" && <Link className="btn primary" to="/quan-tri/cuoc-thi/moi">＋ Tạo cuộc thi</Link>}</div>
      {err && <p className="err">{err}</p>}
      {!cs ? <Loading /> : !cs.length ? <Empty title="Chưa có cuộc thi nào">{me?.role === "ADMIN" ? <Link to="/quan-tri/cuoc-thi/moi">Tạo cuộc thi đầu tiên</Link> : "Quay lại sau nhé."}</Empty> : <>
        {(running.length > 0 || upcoming.length > 0) && <div className="grid2a" style={{ marginBottom: 14 }}>
          {[...running, ...upcoming.slice(0, 2)].slice(0, 2).map(c => <div key={c.key} className="card click" onClick={() => nav(`/cuoc-thi/${c.key}`)}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}><b>{c.name}</b><span className={"phase " + c.phase}>{PHASE[c.phase]}</span></div>
            <div className="small muted">{fmtTime(c.start_at)} · {length(c)} · {c.format.toUpperCase()}</div>
            <div className="clock" style={{ marginTop: 8 }}>{c.phase === "running" ? `Còn ${dur(c.end_at - now)}` : `Bắt đầu sau ${dur(c.start_at - now)}`}</div>
            <div className="small muted">{c.participants} người đã đăng ký{c.joined ? " · bạn đã đăng ký" : ""}</div>
          </div>)}</div>}
        <div className="seg" style={{ maxWidth: 480, marginBottom: 10 }}>{([["all", "Tất cả"], ["running", "Đang diễn ra"], ["upcoming", "Sắp diễn ra"], ["ended", "Đã kết thúc"]] as const).map(([k, t]) =>
          <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{t}</button>)}</div>
        <ListSearch l={l} placeholder="Tìm tên cuộc thi…" />
        <div className="tbl"><table className="t"><thead><tr><th>Cuộc thi</th><th>Bắt đầu</th><th>Thời lượng</th><th>Thể thức</th><th>Người tham gia</th><th>Trạng thái</th></tr></thead><tbody>
          {l.shown.map(c => <tr key={c.key} className="click" onClick={() => nav(`/cuoc-thi/${c.key}`)}>
            <td><b>{c.name}</b><div className="small muted mono">{c.key}{!c.is_public && " · riêng tư"}{c.rated && " · tính điểm"}</div></td>
            <td className="small">{fmtTime(c.start_at)}</td><td className="small">{length(c)}</td><td className="small">{c.format.toUpperCase()}</td>
            <td className="n">{c.participants}{c.joined && <span className="small muted"> · có bạn</span>}</td>
            <td><span className={"phase " + c.phase}>{PHASE[c.phase]}</span></td></tr>)}
        </tbody></table></div>
        <ListPager l={l} /></>}
    </div>);
}

export function ContestPage() {
  const { key = "" } = useParams(); const { me } = useApp();
  const [c, setC] = useState<CDetail | null>(null); const [err, setErr] = useState(""); const [msg, setMsg] = useState("");
  const [tab, setTab] = useState<"info" | "problems" | "rank" | "subs">("problems");
  const now = useNow(1000);
  const load = () => api<CDetail>(`/api/contests/${key}`).then(x => { setC(x); if (x.problems_hidden) setTab(t => t === "problems" ? "info" : t); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, [key, me]);
  // tự tải lại khi cuộc thi chuyển pha (bắt đầu / kết thúc)
  const phase: Phase | null = c ? (now < c.start_at ? "upcoming" : now < c.end_at ? "running" : "ended") : null;
  useEffect(() => { if (c && phase !== c.phase) load(); }, [phase]);
  if (err) return <div className="page"><Empty title={err}><Link to="/cuoc-thi">← Danh sách cuộc thi</Link></Empty></div>;
  if (!c || !phase) return <div className="page"><Loading /></div>;
  const act = (m: "POST" | "DELETE") => api(`/api/contests/${key}/join`, { method: m }).then(() => { setMsg(m === "POST" ? "Đã đăng ký" : "Đã huỷ đăng ký"); load(); }).catch(e => setMsg(e.message));
  const pct = Math.min(100, Math.max(0, (now - c.start_at) / (c.end_at - c.start_at) * 100));
  return (
    <div className="page">
      <div className="small"><Link to="/cuoc-thi">← Cuộc thi</Link></div>
      <div className="chead" style={{ marginTop: 8 }}>
        <div style={{ minWidth: 0 }}><h1>{c.name}</h1>
          <div className="small muted">{fmtTime(c.start_at)} → {fmtTime(c.end_at)} · {length(c)} · thể thức {c.format === "icpc" ? "ICPC (số bài, phạt thời gian)" : "IOI (điểm theo test)"} · {c.participants} người đăng ký</div></div>
        <div className="card" style={{ minWidth: 260 }}>
          <span className={"phase " + phase}>{PHASE[phase]}</span>
          <div className="clock" style={{ marginTop: 6 }}>{phase === "upcoming" ? dur(c.start_at - now) : phase === "running" ? dur(c.end_at - now) : "00:00:00"}</div>
          <div className="small muted">{phase === "upcoming" ? "đến khi bắt đầu" : phase === "running" ? "thời gian còn lại" : "cuộc thi đã kết thúc"}</div>
          {phase === "running" && <div className="ctime"><span style={{ width: `${pct}%` }} /></div>}
          <div style={{ marginTop: 10 }}>
            {!me ? <Link className="btn primary" to="/dang-nhap">Đăng nhập để tham gia</Link>
              : phase === "ended" ? null
              : c.joined ? (phase === "upcoming" ? <button className="btn" onClick={() => act("DELETE")}>Huỷ đăng ký</button> : <span className="v AC">Bạn đang thi</span>)
              : <button className="btn primary" onClick={() => act("POST")}>{phase === "running" ? "Vào thi ngay" : "Đăng ký"}</button>}
            {me?.role === "ADMIN" && <Link className="btn ghost small" style={{ marginLeft: 6 }} to={`/quan-tri/cuoc-thi/${c.key}`}>Sửa</Link>}
          </div>
          {msg && <div className="small" style={{ marginTop: 6 }}>{msg}</div>}
        </div>
      </div>
      <div className="ctabs" role="tablist">
        {([["problems", "Đề bài"], ["rank", "Bảng xếp hạng"], ["subs", "Bài nộp"], ["info", "Thông tin"]] as const).map(([k, t]) =>
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{t}</button>)}
      </div>
      {tab === "info" && <div className="card">{c.description ? <Md text={c.description} /> : <p className="muted">Ban tổ chức chưa viết mô tả.</p>}
        <ul className="small muted">
          <li>Chỉ bài nộp từ trang đề mở trong cuộc thi, trong giờ thi, của người đã đăng ký mới được tính.</li>
          {c.format === "icpc" ? <li>Xếp theo số bài đúng, rồi tổng phạt: số phút từ lúc bắt đầu đến lần đúng đầu tiên, cộng 20 phút cho mỗi lần sai trước đó.</li>
            : <li>Mỗi bài tính điểm theo tỉ lệ test qua; lấy lần nộp cao điểm nhất. Bằng điểm thì ai đạt điểm cuối sớm hơn đứng trước.</li>}
          <li>Trợ lý AI tạm tắt với các đề của cuộc thi cho người đang thi.</li>
        </ul></div>}
      {tab === "problems" && (c.problems_hidden ? <Empty title="Đề sẽ hiện khi cuộc thi bắt đầu">Đăng ký trước để vào thi ngay khi mở.</Empty> :
        <div className="tbl"><table className="t"><thead><tr><th></th><th>Bài</th><th>Tên</th>{c.format === "ioi" && <th>Điểm</th>}<th>Độ khó</th></tr></thead><tbody>
          {c.problems.map(p => <tr key={p.slug}>
            <td><span className={"st " + (p.status || "")}>{p.status === "ac" ? "✓" : p.status === "tried" ? "●" : ""}</span></td>
            <td className="mono"><b>{p.label}</b></td>
            <td><Link to={`/bai/${p.slug}${c.joined && phase === "running" ? `?contest=${c.key}` : ""}`}>{p.title}</Link></td>
            {c.format === "ioi" && <td className="n">{p.points}</td>}
            <td>{phase === "ended" ? <span className={"df " + diffClass(p.rating)}>{p.rating || "?"}</span> : <span className="small muted">ẩn khi đang thi</span>}</td></tr>)}
        </tbody></table></div>)}
      {tab === "rank" && <Ranking ckey={c.key} live={phase === "running"} />}
      {tab === "subs" && (me ? <ContestSubs ckey={c.key} ended={phase === "ended"} /> : <Empty title="Đăng nhập để xem bài nộp" />)}
    </div>);
}

function Ranking({ ckey, live }: { ckey: string; live: boolean }) {
  const [r, setR] = useState<Rank | null>(null);
  useEffect(() => { const f = () => api<Rank>(`/api/contests/${ckey}/ranking`).then(setR).catch(() => {}); f();
    if (live) { const t = setInterval(f, 15000); return () => clearInterval(t); } }, [ckey, live]);
  const l = useList(r?.rows, x => `${x.username} ${x.display_name}`, { key: "rank", size: 50 });
  if (!r) return <Loading />;
  if (!r.rows.length) return <Empty title="Chưa có ai đăng ký" />;
  return <>
    <ListSearch l={l} placeholder="Tìm thí sinh…">{live && <span className="small muted">tự cập nhật mỗi 15 giây</span>}</ListSearch>
    <div className="tbl"><table className="t rk"><thead><tr><th>#</th><th>Thí sinh</th>
      {r.format === "icpc" ? <><th className="cell">Bài</th><th className="cell">Phạt</th></> : <th className="cell">Điểm</th>}
      {r.problems.map(p => <th key={p.slug} className="cell" title={p.slug}>{p.label}{r.format === "ioi" && <div className="small muted">{p.points}</div>}</th>)}</tr></thead><tbody>
      {l.shown.map(x => <tr key={x.username} className={x.me ? "me" : ""}>
        <td className="n"><b>{x.rank}</b></td><td><div style={{ display: "flex", gap: 8, alignItems: "center" }}><Avatar name={x.display_name} src={x.avatar} size={26} /><div><Link to={`/u/${x.username}`}>{x.display_name}</Link><div className="small muted">@{x.username}</div></div></div></td>
        {r.format === "icpc" ? <><td className="cell"><b>{x.solved}</b></td><td className="cell">{x.penalty}</td></> : <td className="cell"><b>{x.score}</b></td>}
        {x.cells.map((cl, i) => {
          if (!cl) return <td key={i} className="cell" />;
          if (r.format === "ioi") return <td key={i} className={"cell " + (cl.ac ? "ac" : cl.score > 0 ? "part" : "wa")}>{cl.score}<div className="small">{cl.tries} lần</div></td>;
          return <td key={i} className={"cell " + (cl.ac ? "ac" : "wa")}>{cl.ac ? <>+{cl.tries > 1 ? cl.tries - 1 : ""}<div className="small">{cl.minute}′</div></> : <>−{cl.tries}</>}</td>;
        })}</tr>)}
    </tbody></table></div>
    <ListPager l={l} />
    {r.format === "icpc" && <p className="small muted">Ô xanh: đã đúng (+số lần sai trước, phút đúng). Ô đỏ: số lần sai. Phạt {r.penalty_minutes} phút mỗi lần sai trước khi đúng.</p>}
  </>;
}

function ContestSubs({ ckey, ended }: { ckey: string; ended: boolean }) {
  const [mine, setMine] = useState(true); const nav = useNavigate();
  const [rows, setRows] = useState<Submission[] | null>(null);
  useEffect(() => { const f = () => api<Submission[]>(`/api/contests/${ckey}/submissions?mine=${mine}`).then(setRows).catch(() => {}); f();
    const t = setInterval(f, 5000); return () => clearInterval(t); }, [ckey, mine]);
  const l = useList(rows, s => `${s.user} ${s.problem_slug} ${s.problem_title} ${s.verdict} ${s.language}`, { key: "csubs" });
  return <>
    <ListSearch l={l} placeholder="Tìm theo bài, kết quả…">{ended && <div className="seg" style={{ width: 220 }}><button className={mine ? "on" : ""} onClick={() => setMine(true)}>Của tôi</button><button className={!mine ? "on" : ""} onClick={() => setMine(false)}>Tất cả</button></div>}</ListSearch>
    {!rows ? <Loading /> : !rows.length ? <Empty title="Chưa có bài nộp trong cuộc thi" /> : <>
      <div className="tbl"><table className="t"><thead><tr><th>Lúc</th><th>Người nộp</th><th>Bài</th><th>Ngôn ngữ</th><th>Kết quả</th><th>Thời gian</th></tr></thead><tbody>
        {l.shown.map(s => <tr key={s.id} className="click" onClick={() => mine && nav(`/bai-nop/${s.id}`)}>
          <td className="small muted">{ago(s.created_at)}</td><td>{s.user}</td><td>{s.problem_slug} · {s.problem_title}</td><td className="small">{LANGS[s.language]?.label}</td>
          <td><span className={"v " + (s.verdict || "")}>{s.verdict || (s.status === "queued" ? "Chờ" : "Đang chấm")}</span> <span className="small muted">{s.passed}/{s.total}</span></td>
          <td className="n small">{s.max_ms} ms</td></tr>)}</tbody></table></div>
      <ListPager l={l} /></>}
  </>;
}
