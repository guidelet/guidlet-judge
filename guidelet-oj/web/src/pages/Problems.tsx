import { useEffect, useMemo, useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { api, Brief, diffClass } from "../api";
import { useApp, tagVi } from "../App";
import { Loading, Empty } from "../components/Brand";

const BANDS: [string, number, number, string][] = [["800–1100", 0, 1199, "d1"], ["1200–1500", 1200, 1599, "d2"], ["1600–1900", 1600, 1999, "d3"], ["2000+", 2000, 9999, "d4"]];
const load = (k: string, d: any) => { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch { return d; } };
const save = (k: string, v: any) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };

function Pager({ page, pages, onPage, size, onSize }: { page: number; pages: number; onPage: (p: number) => void; size: number; onSize: (n: number) => void }) {
  const nums: (number | "…")[] = [];
  for (let i = 1; i <= pages; i++) {
    if (i === 1 || i === pages || Math.abs(i - page) <= 1) nums.push(i);
    else if (nums[nums.length - 1] !== "…") nums.push("…");
  }
  return <nav className="pager" aria-label="Phân trang">
    <button className="pg" disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Trang trước">‹</button>
    {nums.map((n, i) => n === "…" ? <span key={"e" + i} className="pgdots">…</span> :
      <button key={n} className={"pg " + (n === page ? "on" : "")} aria-current={n === page ? "page" : undefined} onClick={() => onPage(n)}>{n}</button>)}
    <button className="pg" disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Trang sau">›</button>
    <label className="small muted pgsize">Mỗi trang <select value={size} onChange={e => onSize(+e.target.value)}>{[25, 50, 100].map(n => <option key={n}>{n}</option>)}</select></label>
  </nav>;
}

export default function Problems() {
  const { me, tags } = useApp(); const nav = useNavigate();
  const [ps, setPs] = useState<Brief[] | null>(null); const [err, setErr] = useState("");
  const [q, setQ] = useState(""); const [sel, setSel] = useState<string[]>([]); const [bands, setBands] = useState<number[]>([]);
  const [status, setStatus] = useState<"all" | "todo" | "ac">("all");
  const [hide, setHide] = useState<boolean>(() => load("oj.hideTags", true));
  const [size, setSize] = useState<number>(() => load("oj.pageSize", 25));
  const [page, setPage] = useState(1);
  useEffect(() => save("oj.pageSize", size), [size]);
  useEffect(() => setPage(1), [q, sel.join(), bands.join(), status, size]);
  useEffect(() => { api<Brief[]>("/api/problems").then(setPs).catch(e => setErr(e.message)); }, [me]);
  const [lv, setLv] = useState<any>(null);
  useEffect(() => { if (me) api("/api/me/level").then(setLv).catch(() => {}); else setLv(null); }, [me]);
  useEffect(() => save("oj.hideTags", hide), [hide]);
  const counts = useMemo(() => { const c: Record<string, number> = {}; (ps || []).forEach(p => p.tags.forEach(t => (c[t] = (c[t] || 0) + 1))); return c; }, [ps]);
  const topTags = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 14).map(x => x[0]);
  const list = (ps || []).filter(p =>
    (!q || (p.title + " " + p.slug).toLowerCase().includes(q.toLowerCase())) &&
    sel.every(t => p.tags.includes(t)) &&
    (!bands.length || bands.some(i => (p.rating || 0) >= BANDS[i][1] && (p.rating || 0) <= BANDS[i][2])) &&
    (status === "all" || (status === "ac" ? p.status === "ac" : p.status !== "ac")));
  const pages = Math.max(1, Math.ceil(list.length / size));
  const cur = Math.min(page, pages);
  const shown = list.slice((cur - 1) * size, cur * size);
  const solved = (ps || []).filter(p => p.status === "ac");
  const bandTotal = BANDS.map(b => (ps || []).filter(p => (p.rating || 0) >= b[1] && (p.rating || 0) <= b[2]).length);
  const byBand = BANDS.map(b => solved.filter(p => (p.rating || 0) >= b[1] && (p.rating || 0) <= b[2]).length);
  const next = (ps || []).filter(p => p.status !== "ac" && p.source_kind === "bank").sort((a, b) => (a.rating || 0) - (b.rating || 0));
  const lvl = solved.length ? Math.max(...solved.map(p => p.rating || 800)) : 800;
  const sugg = next.filter(p => (p.rating || 0) >= lvl - 100).slice(0, 3);
  return (
    <div className="page">
      <div className="plist">
        <aside className="filters">
          <input className="search" placeholder="Tìm tên bài, mã bài…" value={q} onChange={e => setQ(e.target.value)} aria-label="Tìm bài" />
          <div className="fh">Chủ đề</div>
          <div className="taglist">{topTags.map(t => <label key={t}><input type="checkbox" checked={sel.includes(t)} onChange={() => setSel(sel.includes(t) ? sel.filter(x => x !== t) : [...sel, t])} />{tagVi(tags, t)}<span>{counts[t]}</span></label>)}</div>
          <div className="fh">Độ khó</div>
          <div className="chips">{BANDS.map((b, i) => <button key={i} className={"chip " + (bands.includes(i) ? "on" : "")} onClick={() => setBands(bands.includes(i) ? bands.filter(x => x !== i) : [...bands, i])}>{b[0]}</button>)}</div>
          <div className="fh">Trạng thái</div>
          <div className="seg">{([["all", "Tất cả"], ["todo", "Chưa làm"], ["ac", "Đã AC"]] as const).map(([k, l]) => <button key={k} className={status === k ? "on" : ""} onClick={() => setStatus(k)}>{l}</button>)}</div>
          <label style={{ marginTop: 10 }}><input type="checkbox" checked={hide} onChange={e => setHide(e.target.checked)} />Ẩn chủ đề của bài chưa giải</label>
        </aside>
        <div style={{ minWidth: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
            <h1>Bài tập</h1><span className="muted small">{list.length ? `${(cur - 1) * size + 1}–${Math.min(cur * size, list.length)} trong ${list.length} bài` : "0 bài"} · sắp theo độ khó</span>
          </div>
          {err && <p className="err">{err}</p>}
          {!ps ? <Loading /> : !ps.length ? <Empty title="Kho đề đang được nạp">Quay lại sau ít phút.</Empty> :
          <div className="tbl"><table className="t">
            <thead><tr><th></th><th>Mã</th><th>Tên bài</th><th>Độ khó</th><th>Đã giải</th></tr></thead>
            <tbody>{shown.map(p => (
              <tr key={p.slug} className="click" onClick={() => nav(`/bai/${p.slug}`)}>
                <td><span className={"st " + (p.status || "")}>{p.status === "ac" ? "✓" : p.status === "tried" ? "●" : ""}</span></td>
                <td className="mono small">{p.slug}</td>
                <td><Link to={`/bai/${p.slug}`} onClick={e => e.stopPropagation()} style={{ color: "var(--ink)", fontWeight: 500 }}>{p.title}</Link>
                  <div>{hide && p.status !== "ac" ? <span className="tagchip" style={{ fontStyle: "italic", opacity: .7 }}>chủ đề đang ẩn</span> : p.tags.slice(0, 4).map(t => <span key={t} className="tagchip">{tagVi(tags, t)}</span>)}
                  {p.visibility === "private" && <span className="tagchip">· đề của bạn</span>}</div></td>
                <td><span className={"df " + diffClass(p.rating)}>{p.rating || "?"}</span></td>
                <td className="n muted">{p.solved_by || 0}</td>
              </tr>))}</tbody>
          </table></div>}
          {ps && list.length > 0 && <Pager page={cur} pages={pages} onPage={p => { setPage(p); window.scrollTo({ top: 0 }); }} size={size} onSize={setSize} />}
        </div>
        <aside className="side">
          <div className="card"><div className="ck">Tiến độ của bạn</div>
            {me ? <><div className="big">{solved.length}<small> / {(ps || []).length} bài đã giải</small></div>
              <div className="bands">{BANDS.map((b, i) => <div key={i} className="bandrow">
                <span className={"df " + b[3]}>{b[0]}</span>
                <div className="bars"><span style={{ width: `${(byBand[i] / Math.max(1, bandTotal[i])) * 100}%`, background: `var(--${["ok", "accent", "amber", "bad"][i]})` }} /></div>
                <span className="mono small">{byBand[i]}/{bandTotal[i]}</span></div>)}</div></>
              : <p className="small muted"><Link to="/dang-nhap">Đăng nhập</Link> để lưu tiến độ và dùng trợ lý.</p>}
          </div>
          {me && lv && <div className="card"><div className="ck">Cấp độ của bạn</div>
            <div className="lvl"><span className={"lvbadge " + (lv.confident ? "" : "pending")}>{lv.confident ? lv.level : "?"}</span><b>{lv.level_name}</b></div>
            <div className="lvsteps">{["L1", "L2", "L3", "L4"].map(c => <span key={c} className={lv.confident && c <= lv.level ? "on" : ""} />)}</div>
            {lv.confident ? <div className="small muted">{lv.progress_to_next !== null ? `Đã đi được ${Math.round(lv.progress_to_next * 100)}% tới cấp tiếp theo · ` : ""}dựa trên {lv.n_obs} lượt nộp</div>
              : <div className="small muted">Nộp thêm {5 - lv.n_obs} lượt (đúng hoặc sai đều được) để hệ thống xếp cấp cho bạn.</div>}
          </div>}
          <div className="card"><div className="ck">Nên làm tiếp</div>
            {(lv?.recommendations?.length ? lv.recommendations : sugg).map((p: any) => <Link key={p.slug} className="nx" to={`/bai/${p.slug}`}><span className={"df " + diffClass(p.rating)}>{p.rating}</span>
              <span style={{ flex: 1 }}>{p.title}</span>{p.p_ac != null && <span className="small muted" title="Xác suất AC ở lần nộp đầu theo mô hình người học">{Math.round(p.p_ac * 100)}%</span>}</Link>)}
            <div className="small muted" style={{ marginTop: 6 }}>{lv?.recommendations?.length ? "Bài vừa sức: khả năng AC lần đầu khoảng 45–80% theo mô hình người học" : "Chọn theo bài khó nhất bạn đã giải"}</div>
          </div>
        </aside>
      </div>
    </div>
  );
}
