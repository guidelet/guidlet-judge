import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, Me } from "../api";
import { useApp } from "../App";
import { Mark } from "../components/Brand";

export default function Login() {
  const { setMe } = useApp(); const nav = useNavigate();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [f, setF] = useState({ username: "", password: "", display_name: "", consent_training: false, invite: new URLSearchParams(location.search).get("moi") || "" });
  const [needInvite, setNeedInvite] = useState(false);
  useEffect(() => { api("/api/signup-info").then(x => setNeedInvite(x.invite_required)).catch(() => {}); if (f.invite) setMode("register"); }, []);
  const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try { setMe(await api<Me>(`/api/auth/${mode}`, { method: "POST", json: f })); nav(-1); }
    catch (x: any) { setErr(x.message); } finally { setBusy(false); }
  };
  return (
    <div className="page"><form className="card login" onSubmit={submit}>
      <div className="hero-login"><Mark size={56} /><h1>Guidelet OJ</h1><span className="muted small">Luyện giải thuật, có trợ lý chỉ ra bạn sai ở đâu.</span></div>
      <div className="seg" style={{ marginBottom: 14 }}>
        <button type="button" className={mode === "login" ? "on" : ""} onClick={() => setMode("login")}>Đăng nhập</button>
        <button type="button" className={mode === "register" ? "on" : ""} onClick={() => setMode("register")}>Tạo tài khoản</button>
      </div>
      <div className="field"><label htmlFor="u">Tên đăng nhập</label><input id="u" autoComplete="username" value={f.username} onChange={e => setF({ ...f, username: e.target.value })} required /></div>
      {mode === "register" && needInvite && <div className="field"><label htmlFor="iv">Mã mời</label><input id="iv" value={f.invite} onChange={e => setF({ ...f, invite: e.target.value })} placeholder="Người mời bạn sẽ gửi mã này" required /></div>}
      {mode === "register" && <div className="field"><label htmlFor="d">Tên hiển thị</label><input id="d" value={f.display_name} onChange={e => setF({ ...f, display_name: e.target.value })} /></div>}
      <div className="field"><label htmlFor="p">Mật khẩu</label><input id="p" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={f.password} onChange={e => setF({ ...f, password: e.target.value })} required minLength={6} /></div>
      {mode === "register" && <label className="small" style={{ display: "flex", gap: 8, alignItems: "flex-start", margin: "4px 0 12px" }}>
        <input type="checkbox" checked={f.consent_training} onChange={e => setF({ ...f, consent_training: e.target.checked })} />
        <span>Đồng ý cho dùng lịch sử trò chuyện với trợ lý (đã ẩn danh) để cải thiện trợ lý. Bạn có thể đổi ý sau.</span></label>}
      {err && <p className="err">{err}</p>}
      <button className="btn primary" style={{ width: "100%" }} disabled={busy}>{mode === "login" ? "Đăng nhập" : "Tạo tài khoản"}</button>
    </form></div>
  );
}
