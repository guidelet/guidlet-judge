import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, Me } from "../api";
import { useApp, NeedLogin } from "../App";

export default function Account() {
  const { me, setMe } = useApp(); const nav = useNavigate();
  const [pw, setPw] = useState({ old_password: "", new_password: "", again: "" }); const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  if (!me) return <div className="page"><NeedLogin what="xem tài khoản" /></div>;
  const change = async (e: React.FormEvent) => {
    e.preventDefault(); setErr(""); setMsg("");
    if (pw.new_password !== pw.again) { setErr("Hai lần nhập mật khẩu mới không khớp"); return; }
    try { setMe(await api<Me>("/api/me/password", { method: "POST", json: pw })); setPw({ old_password: "", new_password: "", again: "" }); setMsg("Đã đổi mật khẩu"); if (me.must_change_password) nav("/"); }
    catch (x: any) { setErr(x.message); }
  };
  const consent = async (v: boolean) => setMe(await api<Me>("/api/me", { method: "PATCH", json: { consent_training: v } }));
  return (
    <div className="page" style={{ maxWidth: 560 }}>
      <h1>Tài khoản</h1><p className="muted">{me.display_name} · @{me.username}{me.role === "ADMIN" && " · quản trị viên"}</p>
      {me.must_change_password && <div className="banner">Quản trị viên đã đặt lại mật khẩu của bạn. Hãy đặt mật khẩu mới để tiếp tục.</div>}
      <form className="card" style={{ marginTop: 14 }} onSubmit={change}><h2>Đổi mật khẩu</h2>
        <div className="field"><label htmlFor="o">Mật khẩu hiện tại</label><input id="o" type="password" autoComplete="current-password" value={pw.old_password} onChange={e => setPw({ ...pw, old_password: e.target.value })} required /></div>
        <div className="field"><label htmlFor="n">Mật khẩu mới</label><input id="n" type="password" autoComplete="new-password" minLength={6} value={pw.new_password} onChange={e => setPw({ ...pw, new_password: e.target.value })} required /></div>
        <div className="field"><label htmlFor="a">Nhập lại mật khẩu mới</label><input id="a" type="password" autoComplete="new-password" value={pw.again} onChange={e => setPw({ ...pw, again: e.target.value })} required /></div>
        {err && <p className="err">{err}</p>}{msg && <p style={{ color: "var(--ok)" }}>{msg}</p>}
        <button className="btn primary">Đổi mật khẩu</button></form>
      <div className="card" style={{ marginTop: 14 }}><h2>Dữ liệu</h2>
        <label style={{ display: "flex", gap: 8 }}><input type="checkbox" checked={me.consent_training} onChange={e => consent(e.target.checked)} />
          <span>Cho dùng lịch sử trò chuyện với trợ lý (đã ẩn danh) để cải thiện trợ lý.</span></label></div>
    </div>);
}
