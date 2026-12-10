import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { useApp, NeedLogin } from "../App";
import { Empty, Loading } from "../components/Brand";
import { useList, ListSearch, ListPager } from "../components/List";

type Mine = { slug: string; title: string; build: string; status_note: string; n_tests: number; source_kind: string };

export default function MyProblems() {
  const { me } = useApp(); const nav = useNavigate();
  const [rows, setRows] = useState<Mine[] | null>(null); const [err, setErr] = useState("");
  const l = useList(rows, m => `${m.slug} ${m.title} ${m.build} ${m.status_note}`, { key: "mine" });
  const load = () => api<Mine[]>("/api/my-problems").then(setRows).catch(e => setErr(e.message));
  useEffect(() => { if (me) { load(); const t = setInterval(load, 8000); return () => clearInterval(t); } }, [me]);
  if (!me) return <div className="page"><NeedLogin what="xem đề của bạn" /></div>;
  return (
    <div className="page">
      <div className="toolbar"><h1 style={{ margin: 0 }}>Đề của tôi</h1><Link className="btn primary" to="/?q=M%C3%ACnh%20mu%E1%BB%91n%20t%E1%BA%A1o%20m%E1%BB%99t%20%C4%91%E1%BB%81%3A%20">＋ Tạo đề với Guidelet AI</Link></div>
      {err && <p className="err">{err}</p>}
      {!rows ? <Loading /> : !rows.length ? <Empty title="Bạn chưa tạo đề nào"><Link to="/">Kể ý tưởng hoặc dán đề cho Guidelet AI</Link></Empty> :
      <><ListSearch l={l} placeholder="Tìm mã, tên đề…" />
      <div className="tbl"><table className="t"><thead><tr><th>Mã</th><th>Tên</th><th>Nguồn</th><th>Trạng thái</th></tr></thead><tbody>
        {l.shown.map(m => <tr key={m.slug} className="click" onClick={() => nav(`/bai/${m.slug}`)}><td className="mono small">{m.slug}</td><td>{m.title}</td>
          <td className="small">{m.source_kind === "user_pasted" ? "Dán vào" : "Từ ý tưởng"}</td>
          <td className="small">{m.build === "ready" ? <span className="v AC">Sẵn sàng</span> : m.build === "building" ? <span className="v TLE">Đang dựng</span> : <span className="v">Nháp</span>} <span className="muted">{m.status_note}</span>
            {m.build === "draft" && <button className="lnk" style={{ marginLeft: 8 }} onClick={e => { e.stopPropagation(); api(`/api/my-problems/${m.slug}/rebuild`, { method: "POST" }).then(load).catch(x => setErr(x.message)); }}>Dựng lại</button>}</td></tr>)}
      </tbody></table></div>
      <ListPager l={l} /></>}
    </div>);
}
