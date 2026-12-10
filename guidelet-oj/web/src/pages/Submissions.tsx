import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, Submission, LANGS, ago } from "../api";
import { useApp, NeedLogin } from "../App";
import { Empty } from "../components/Brand";
import { useList, ListSearch, ListPager } from "../components/List";

export default function Submissions() {
  const { me } = useApp(); const nav = useNavigate();
  const [mine, setMine] = useState(true); const [rows, setRows] = useState<Submission[] | null>(null);
  const l = useList(rows, s => `${s.user} ${s.problem_slug} ${s.problem_title} ${s.verdict || ""} ${LANGS[s.language]?.label || s.language}`, { key: "subs" });
  useEffect(() => { if (!me) return; const load = () => api<Submission[]>(`/api/submissions?mine=${mine}`).then(setRows).catch(() => {});
    load(); const t = setInterval(load, 4000); return () => clearInterval(t); }, [me, mine]);
  if (!me) return <div className="page"><NeedLogin what="xem bài nộp" /></div>;
  return (
    <div className="page">
      <div style={{ display: "flex", alignItems: "center", gap: 14, marginBottom: 12 }}><h1>Bài nộp</h1>
        <div className="seg" style={{ width: 220 }}><button className={mine ? "on" : ""} onClick={() => setMine(true)}>Của tôi</button><button className={!mine ? "on" : ""} onClick={() => setMine(false)}>Tất cả</button></div></div>
      {!rows ? <div className="empty">Đang tải…</div> : !rows.length ? <Empty title="Chưa có bài nộp nào">Chọn một bài trong mục Bài tập để bắt đầu.</Empty> :
      <><ListSearch l={l} placeholder="Tìm theo người nộp, bài, kết quả, ngôn ngữ…" />
      <div className="tbl"><table className="t"><thead><tr><th>Lúc</th><th>Người nộp</th><th>Bài</th><th>Ngôn ngữ</th><th>Kết quả</th><th>Thời gian</th></tr></thead><tbody>
        {l.shown.map(s => <tr key={s.id} className="click" onClick={() => mine && nav(`/bai-nop/${s.id}`)}>
          <td className="small muted n">{ago(s.created_at)}</td><td>{s.user}</td><td>{s.problem_slug} · {s.problem_title}</td><td className="small">{LANGS[s.language]?.label}</td>
          <td><span className={"v " + (s.verdict || "")}>{s.verdict || (s.status === "queued" ? "Chờ" : "Đang chấm")}</span> <span className="small muted">{s.passed}/{s.total}</span></td>
          <td className="n small">{s.max_ms} ms</td></tr>)}</tbody></table></div>
      <ListPager l={l} /></>}
    </div>
  );
}
