import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, Me } from "../api";
import { useApp, NeedLogin } from "../App";
import Avatar from "../components/Avatar";
import { Bio } from "../md";

const readFile = (f: File) => new Promise<string>((ok, bad) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.onerror = bad; r.readAsDataURL(f); });
const IMG_TYPES = ["image/png", "image/jpeg", "image/webp", "image/gif"];
const days = (t: number) => Math.max(1, Math.ceil((t - Date.now() / 1000) / 86400));

export default function Account() {
  const { me, setMe } = useApp(); const nav = useNavigate();
  const [pw, setPw] = useState({ old_password: "", new_password: "", again: "" }); const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  const [name, setName] = useState(me?.display_name || ""); const [nameMsg, setNameMsg] = useState<{ ok?: string; err?: string }>({});
  const [bio, setBio] = useState(me?.bio || ""); const [bioMsg, setBioMsg] = useState<{ ok?: string; err?: string }>({}); const [preview, setPreview] = useState(false);
  const [avMsg, setAvMsg] = useState<{ ok?: string; err?: string }>({}); const [busy, setBusy] = useState("");
  const avIn = useRef<HTMLInputElement>(null); const bioIn = useRef<HTMLInputElement>(null); const ta = useRef<HTMLTextAreaElement>(null);
  if (!me) return <div className="page"><NeedLogin what="xem tài khoản" /></div>;
  const change = async (e: React.FormEvent) => {
    e.preventDefault(); setErr(""); setMsg("");
    if (pw.new_password !== pw.again) { setErr("Hai lần nhập mật khẩu mới không khớp"); return; }
    try { setMe(await api<Me>("/api/me/password", { method: "POST", json: pw })); setPw({ old_password: "", new_password: "", again: "" }); setMsg("Đã đổi mật khẩu"); if (me.must_change_password) nav("/"); }
    catch (x: any) { setErr(x.message); }
  };
  const consent = async (v: boolean) => setMe(await api<Me>("/api/me", { method: "PATCH", json: { consent_training: v } }));
  const pick = async (f: File | undefined, kind: "avatar" | "bio") => {
    const set = kind === "avatar" ? setAvMsg : setBioMsg; set({});
    if (!f) return;
    if (!IMG_TYPES.includes(f.type)) { set({ err: "Chỉ nhận ảnh PNG, JPEG, WebP hoặc GIF" }); return; }
    if (f.size > 5 * 1024 * 1024) { set({ err: "Ảnh lớn hơn 5 MB" }); return; }
    setBusy(kind);
    try {
      const r = await api<any>("/api/me/media", { method: "POST", json: { data: await readFile(f), kind } });
      if (kind === "avatar") { setMe(r.me); set({ ok: "Đã đổi ảnh đại diện" }); }
      else {
        const el = ta.current; const pos = el ? el.selectionStart : bio.length;
        const ins = (pos > 0 && bio[pos - 1] !== "\n" ? "\n" : "") + r.markdown + "\n";
        setBio(bio.slice(0, pos) + ins + bio.slice(pos)); set({ ok: "Đã chèn ảnh; nhớ bấm Lưu bio" });
      }
    } catch (x: any) { set({ err: x.message }); } finally { setBusy(""); if (avIn.current) avIn.current.value = ""; if (bioIn.current) bioIn.current.value = ""; }
  };
  const saveName = async () => { setNameMsg({}); try { setMe(await api<Me>("/api/me/profile", { method: "PUT", json: { display_name: name } })); setNameMsg({ ok: "Đã đổi tên hiển thị" }); } catch (x: any) { setNameMsg({ err: x.message }); } };
  const saveBio = async () => { setBioMsg({}); try { setMe(await api<Me>("/api/me/profile", { method: "PUT", json: { bio } })); setBioMsg({ ok: "Đã lưu bio" }); } catch (x: any) { setBioMsg({ err: x.message }); } };
  const locked = !!me.name_next_change_at && me.name_next_change_at > Date.now() / 1000;
  const nImg = (bio.match(/!\[[^\]]*\]\(/g) || []).length;
  const Note = ({ m }: { m: { ok?: string; err?: string } }) => <>{m.err && <p className="err">{m.err}</p>}{m.ok && <p style={{ color: "var(--ok)" }}>{m.ok}</p>}</>;
  return (
    <div className="page" style={{ maxWidth: 640 }}>
      <h1>Tài khoản</h1><p className="muted">{me.display_name} · @{me.username}{me.role === "ADMIN" && " · quản trị viên"} · <Link to={`/u/${me.username}`}>Xem trang cá nhân</Link></p>
      {me.must_change_password && <div className="banner">Quản trị viên đã đặt lại mật khẩu của bạn. Hãy đặt mật khẩu mới để tiếp tục.</div>}

      <div className="card" style={{ marginTop: 14 }}><h2>Hồ sơ</h2>
        <div className="avrow">
          <Avatar name={me.display_name} src={me.avatar} size={72} />
          <div>
            <input ref={avIn} type="file" accept={IMG_TYPES.join(",")} hidden onChange={e => pick(e.target.files?.[0], "avatar")} />
            <button className="btn" disabled={busy === "avatar"} onClick={() => avIn.current?.click()}>{busy === "avatar" ? "Đang tải lên…" : "Đổi ảnh đại diện"}</button>
            {me.avatar && <button className="btn ghost" style={{ marginLeft: 6 }} onClick={async () => setMe(await api<Me>("/api/me/avatar", { method: "DELETE" }))}>Bỏ ảnh</button>}
            <div className="small muted">PNG, JPEG, WebP hoặc GIF, tối đa 5 MB. Ảnh được cắt vuông ở giữa.</div>
          </div>
        </div>
        <Note m={avMsg} />

        <div className="field" style={{ marginTop: 14 }}><label htmlFor="dn">Tên hiển thị</label>
          <div style={{ display: "flex", gap: 8 }}><input id="dn" value={name} maxLength={40} disabled={locked} onChange={e => setName(e.target.value)} style={{ flex: 1 }} />
            <button className="btn primary" disabled={locked || !name.trim() || name.trim() === me.display_name} onClick={saveName}>Đổi tên</button></div>
          <div className="small muted">{locked ? `Bạn vừa đổi tên; đổi lại được sau ${days(me.name_next_change_at)} ngày nữa.` : "2–40 ký tự. Chỉ đổi được 7 ngày một lần."}</div></div>
        <Note m={nameMsg} />

        <div className="field" style={{ marginTop: 14 }}><label htmlFor="bio">Giới thiệu (bio)</label>
          <div className="seg" style={{ width: 200, marginBottom: 6 }}><button className={!preview ? "on" : ""} onClick={() => setPreview(false)}>Viết</button><button className={preview ? "on" : ""} onClick={() => setPreview(true)}>Xem trước</button></div>
          {preview ? <div className="card" style={{ minHeight: 120 }}>{bio.trim() ? <Bio text={bio} clamp={false} /> : <span className="muted small">Chưa có nội dung</span>}</div>
            : <textarea id="bio" ref={ta} rows={8} value={bio} maxLength={2000} onChange={e => setBio(e.target.value)}
              placeholder={"Viết đôi dòng về bạn. Hỗ trợ Markdown: **đậm**, *nghiêng*, danh sách, [liên kết](https://...)."} />}
          <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginTop: 6 }}>
            <input ref={bioIn} type="file" accept={IMG_TYPES.join(",")} hidden onChange={e => pick(e.target.files?.[0], "bio")} />
            <button className="btn" disabled={busy === "bio" || nImg >= 4 || preview} onClick={() => bioIn.current?.click()}>{busy === "bio" ? "Đang tải ảnh…" : "Chèn ảnh"}</button>
            <button className="btn primary" onClick={saveBio} disabled={bio === (me.bio || "")}>Lưu bio</button>
            <span className="small muted" style={{ marginLeft: "auto" }}>{bio.length}/2000 · {nImg}/4 ảnh</span>
          </div>
          <div className="small muted">Liên kết chỉ nhận http(s):// hoặc đường dẫn trong trang (tối đa 10). Ảnh phải tải lên bằng nút “Chèn ảnh”. Không nhận HTML.</div></div>
        <Note m={bioMsg} />
      </div>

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
