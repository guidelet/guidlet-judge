import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, Brief, diffClass } from "../api";
import { useApp } from "../App";

type Concept = { tag: string; name: string; total: number; done: number; mastery: number; problems: Brief[] };
type Level = { level: string; concepts: Concept[] };

export default function Roadmap() {
  const { me } = useApp();
  const [lv, setLv] = useState<Level[] | null>(null); const [cur, setCur] = useState<string>("");
  useEffect(() => { api<Level[]>("/api/roadmap").then(x => { setLv(x); const first = x.flatMap(l => l.concepts).find(c => c.mastery < 1); setCur(first?.tag || ""); }); }, [me]);
  if (!lv) return <div className="page empty">Đang tải…</div>;
  const all = lv.flatMap(l => l.concepts); const c = all.find(x => x.tag === cur) || all[0];
  const doneAll = all.reduce((a, x) => a + Math.min(x.done, 8), 0), needAll = all.reduce((a, x) => a + Math.min(x.total, 8), 0);
  return (
    <div className="page"><div className="rmap">
      <aside style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <div className="card" style={{ marginBottom: 8 }}><div className="ck">Lộ trình chuẩn</div><b>{all.length} chủ đề</b>
          <div className="small muted" style={{ margin: "2px 0 8px" }}>{doneAll} / {needAll} bài trọng tâm</div>
          <div className="bars"><span style={{ width: `${(doneAll / Math.max(1, needAll)) * 100}%` }} /></div></div>
        {lv.map(l => <div key={l.level}><div className="fh">{l.level}</div>
          {l.concepts.map(x => <button key={x.tag} className={"cn " + (x.tag === c?.tag ? "on" : "")} onClick={() => setCur(x.tag)}>
            <span className={"ring " + (x.mastery >= 1 ? "done" : x.done ? "part" : "")} />{x.name}<span className="c">{x.done}/{Math.min(x.total, 8)}</span></button>)}</div>)}
      </aside>
      {c && <div style={{ minWidth: 0 }}>
        <h1>{c.name}</h1>
        <div className="muted small" style={{ marginBottom: 10 }}>{c.total} bài trong kho · giải 8 bài để hoàn thành chủ đề</div>
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 14 }}><span className="small muted">Mức thành thạo</span>
          <div className="bars" style={{ flex: 1 }}><span style={{ width: `${c.mastery * 100}%` }} /></div><b className="mono">{Math.round(c.mastery * 100)}%</b></div>
        <div className="tbl"><table className="t"><thead><tr><th></th><th>Bài luyện (dễ đến khó)</th><th>Độ khó</th></tr></thead><tbody>
          {c.problems.map(p => <tr key={p.slug}><td><span className={"st " + (p.status || "")}>{p.status === "ac" ? "✓" : p.status === "tried" ? "●" : ""}</span></td>
            <td><Link to={`/bai/${p.slug}`}>{p.title}</Link></td><td><span className={"df " + diffClass(p.rating)}>{p.rating}</span></td></tr>)}</tbody></table></div>
      </div>}
      <aside className="side">
        <div className="card"><div className="ck">Cách dùng</div><p className="small">Làm theo thứ tự từ L1. Mỗi chủ đề có bài sắp từ dễ đến khó. Khi kẹt, mở trợ lý trong trang làm bài và chọn “Gợi ý 1”.</p></div>
        <div className="card"><div className="ck">Sắp có</div><p className="small muted">Lộ trình cá nhân theo mục tiêu (ví dụ “Codeforces 1600 trong 10 tuần”) và bài giảng kèm nguồn cho từng chủ đề.</p></div>
      </aside>
    </div></div>
  );
}
