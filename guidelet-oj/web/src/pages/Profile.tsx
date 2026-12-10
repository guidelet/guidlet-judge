import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ago, diffClass, LANGS, Submission, VERDICT_VI } from "../api";
import { useApp, tagVi } from "../App";
import { Empty, Loading } from "../components/Brand";
import { useList, ListSearch, ListPager } from "../components/List";
import Avatar from "../components/Avatar";
import { Bio } from "../md";

type Prof = { username: string; display_name: string; avatar: string | null; bio: string; role: string; joined_at: number; is_me: boolean;
  level: { level: string; level_name: string; n_obs: number; progress_to_next: number | null } | null;
  stats: { solved: number; tried: number; submissions: number; ac_rate: number | null; created: number };
  bands: number[]; verdicts: Record<string, number>; languages: Record<string, number>; days: Record<string, number>;
  tags: [string, number][]; solved: { slug: string; title: string; rating: number | null; at: number }[];
  contests: { key: string; name: string; start_at: number; phase: string }[]; recent: Submission[] };

const BANDS = ["Dễ", "Trung bình", "Khó", "Rất khó"];
const BAND_COLOR = ["ok", "accent", "amber", "bad"];

function Heat({ days }: { days: Record<string, number> }) {
  // 26 tuần gần nhất, cột = tuần, hàng = thứ
  const cells: { d: string; n: number }[] = [];
  const end = new Date(); end.setHours(0, 0, 0, 0);
  const start = new Date(end); start.setDate(end.getDate() - 7 * 26 + 1 - ((end.getDay() + 6) % 7 === 6 ? 0 : 0));
  start.setDate(start.getDate() - ((start.getDay() + 6) % 7));
  for (let t = new Date(start); t <= end; t.setDate(t.getDate() + 1)) {
    const d = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
    cells.push({ d, n: days[d] || 0 });
  }
  const lv = (n: number) => n === 0 ? "" : n < 2 ? "h1" : n < 4 ? "h2" : n < 8 ? "h3" : "h4";
  const total = cells.reduce((a, c) => a + c.n, 0);
  return <div className="card"><div className="ck">Hoạt động 26 tuần qua <span className="muted small">· {total} bài nộp</span></div>
    <div className="heat" role="img" aria-label={`${total} bài nộp trong 26 tuần`}>{cells.map(c => <i key={c.d} className={lv(c.n)} title={`${c.d}: ${c.n} bài nộp`} />)}</div></div>;
}

export default function Profile() {
  const { username = "" } = useParams(); const { tags } = useApp(); const nav = useNavigate();
  const [p, setP] = useState<Prof | null>(null); const [err, setErr] = useState("");
  const [tab, setTab] = useState<"solved" | "recent" | "contests">("solved");
  useEffect(() => { setP(null); api<Prof>(`/api/users/${username}`).then(setP).catch(e => setErr(e.message)); }, [username]);
  const ls = useList(p?.solved, x => `${x.slug} ${x.title}`, { key: "psolved" });
  const lr = useList(p?.recent, x => `${x.problem_slug} ${x.problem_title} ${x.verdict} ${x.language}`, { key: "precent", size: 10 });
  const lc = useList(p?.contests, x => `${x.key} ${x.name}`, { key: "pcontests", size: 10 });
  if (err) return <div className="page"><Empty title={err} /></div>;
  if (!p) return <div className="page"><Loading /></div>;
  const verdictTotal = Object.values(p.verdicts).reduce((a, b) => a + b, 0) || 1;
  const bandMax = Math.max(1, ...p.bands);
  return (
    <div className="page">
      <div className="prof">
        <aside className="side">
          <div className="card pcard">
            <Avatar name={p.display_name} src={p.avatar} size={96} className="pavatar" />
            <h1 style={{ margin: "4px 0 0", fontSize: 20 }}>{p.display_name}</h1>
            <div className="muted small">@{p.username}{p.role === "ADMIN" && " · quản trị viên"}</div>
            <div className="muted small">Tham gia {new Date(p.joined_at * 1000).toLocaleDateString("vi-VN")}</div>
            {p.level ? <div style={{ marginTop: 6 }}><span className="lvbadge">{p.level.level}</span> <b>{p.level.level_name}</b>
              {p.level.progress_to_next !== null && <div className="small muted">{Math.round(p.level.progress_to_next * 100)}% tới cấp tiếp theo</div>}</div>
              : <div className="small muted" style={{ marginTop: 6 }}>Chưa xếp cấp (cần thêm bài nộp)</div>}
            {p.is_me && <Link className="btn small" style={{ marginTop: 8 }} to="/tai-khoan">Sửa hồ sơ</Link>}
          </div>
          {(p.bio || p.is_me) && <div className="card"><div className="ck">Giới thiệu</div>
            {p.bio ? <Bio text={p.bio} /> : <div className="small muted">Bạn chưa viết giới thiệu. <Link to="/tai-khoan#bio">Viết bio</Link> để mọi người biết thêm về bạn.</div>}</div>}
          <div className="card"><div className="ck">Kết quả các lần nộp</div>
            {Object.keys(p.verdicts).length ? Object.entries(p.verdicts).sort((a, b) => b[1] - a[1]).map(([v, n]) =>
              <div key={v} className="bandrow"><span className={"v " + v}>{v}</span>
                <div className="bars"><span style={{ width: `${n / verdictTotal * 100}%`, background: v === "AC" ? "var(--ok)" : "var(--bad)" }} /></div>
                <span className="mono small" title={VERDICT_VI[v]}>{n}</span></div>) : <div className="small muted">Chưa có</div>}</div>
          <div className="card"><div className="ck">Ngôn ngữ</div><div className="chipsrow">
            {Object.entries(p.languages).sort((a, b) => b[1] - a[1]).map(([k, n]) => <span key={k} className="tagchip">{LANGS[k]?.label || k} · {n}</span>)}
            {!Object.keys(p.languages).length && <span className="small muted">Chưa có</span>}</div></div>
        </aside>
        <div style={{ minWidth: 0 }}>
          <div className="pstats">
            <div className="card"><div className="ck">Đã giải</div><div className="big">{p.stats.solved}</div></div>
            <div className="card"><div className="ck">Đã thử</div><div className="big">{p.stats.tried}</div></div>
            <div className="card"><div className="ck">Bài nộp</div><div className="big">{p.stats.submissions}</div></div>
            <div className="card"><div className="ck">Tỉ lệ AC</div><div className="big">{p.stats.ac_rate === null ? "—" : `${Math.round(p.stats.ac_rate * 100)}%`}</div></div>
            <div className="card"><div className="ck">Cuộc thi</div><div className="big">{p.contests.length}</div></div>
          </div>
          <Heat days={p.days} />
          <div className="grid2a" style={{ marginTop: 14 }}>
            <div className="card"><div className="ck">Bài đã giải theo độ khó</div>
              <div className="bands">{BANDS.map((b, i) => <div key={i} className="bandrow"><span className={"df d" + (i + 1)}>{b}</span>
                <div className="bars"><span style={{ width: `${p.bands[i] / bandMax * 100}%`, background: `var(--${BAND_COLOR[i]})` }} /></div>
                <span className="mono small">{p.bands[i]}</span></div>)}</div></div>
            <div className="card"><div className="ck">Chủ đề thế mạnh</div><div className="chipsrow">
              {p.tags.length ? p.tags.map(([t, n]) => <span key={t} className="tagchip">{tagVi(tags, t)} · {n}</span>) : <span className="small muted">Giải vài bài để thấy chủ đề</span>}</div></div>
          </div>
          <div className="ctabs" role="tablist">
            {([["solved", `Bài đã giải (${p.solved.length})`], ["recent", "Nộp gần đây"], ["contests", `Cuộc thi (${p.contests.length})`]] as const).map(([k, t]) =>
              <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{t}</button>)}</div>
          {tab === "solved" && (!p.solved.length ? <Empty title="Chưa giải bài nào" /> : <>
            <ListSearch l={ls} placeholder="Tìm bài đã giải…" />
            <div className="tbl"><table className="t"><thead><tr><th>Mã</th><th>Tên bài</th><th>Độ khó</th><th>Giải lúc</th></tr></thead><tbody>
              {ls.shown.map(x => <tr key={x.slug} className="click" onClick={() => nav(`/bai/${x.slug}`)}><td className="mono small">{x.slug}</td><td>{x.title}</td>
                <td><span className={"df " + diffClass(x.rating)}>{x.rating || "?"}</span></td><td className="small muted">{ago(x.at)}</td></tr>)}</tbody></table></div>
            <ListPager l={ls} /></>)}
          {tab === "recent" && (!p.recent.length ? <Empty title="Chưa có bài nộp" /> : <>
            <ListSearch l={lr} placeholder="Tìm theo bài, kết quả…" />
            <div className="tbl"><table className="t"><thead><tr><th>Lúc</th><th>Bài</th><th>Ngôn ngữ</th><th>Kết quả</th><th>Thời gian</th></tr></thead><tbody>
              {lr.shown.map(s => <tr key={s.id} className={p.is_me ? "click" : ""} onClick={() => p.is_me && nav(`/bai-nop/${s.id}`)}>
                <td className="small muted">{ago(s.created_at)}</td><td><Link to={`/bai/${s.problem_slug}`} onClick={e => e.stopPropagation()}>{s.problem_slug}</Link> · {s.problem_title}</td>
                <td className="small">{LANGS[s.language]?.label}</td><td><span className={"v " + (s.verdict || "")}>{s.verdict || s.status}</span> <span className="small muted">{s.passed}/{s.total}</span></td>
                <td className="n small">{s.max_ms} ms</td></tr>)}</tbody></table></div>
            <ListPager l={lr} /></>)}
          {tab === "contests" && (!p.contests.length ? <Empty title="Chưa tham gia cuộc thi nào"><Link to="/cuoc-thi">Xem các cuộc thi</Link></Empty> : <>
            <ListSearch l={lc} placeholder="Tìm cuộc thi…" />
            <div className="tbl"><table className="t"><thead><tr><th>Cuộc thi</th><th>Bắt đầu</th><th>Trạng thái</th></tr></thead><tbody>
              {lc.shown.map(c => <tr key={c.key} className="click" onClick={() => nav(`/cuoc-thi/${c.key}`)}><td>{c.name}</td>
                <td className="small">{new Date(c.start_at * 1000).toLocaleString("vi-VN")}</td>
                <td><span className={"phase " + c.phase}>{{ upcoming: "Sắp diễn ra", running: "Đang diễn ra", ended: "Đã kết thúc" }[c.phase]}</span></td></tr>)}</tbody></table></div>
            <ListPager l={lc} /></>)}
        </div>
      </div>
    </div>);
}
