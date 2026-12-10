import { useEffect, useState } from "react";
import { Link, NavLink, Route, Routes, useNavigate, useParams } from "react-router-dom";
import Editor from "@monaco-editor/react";
import { api, ago, diffClass, LANGS } from "../api";
import { Md } from "../md";
import { useApp } from "../App";
import { HintCredit, hintLabels, hintReasons, loadingHint } from "../components/SubmissionFeedback";
import { Empty, Loading } from "../components/Brand";
import { useList, ListSearch, ListPager } from "../components/List";

import { isDark } from "../theme";
const dark = isDark;
const when = (t?: number | null) => t ? new Date(t * 1000).toLocaleString("vi-VN") : "—";

export default function Admin() {
  const { me } = useApp();
  if (!me) return <div className="page"><Empty title="Đăng nhập bằng tài khoản quản trị" /></div>;
  if (me.role !== "ADMIN") return <div className="page"><Empty title="Chỉ quản trị viên được vào khu này" /></div>;
  return (
    <div className="page admin">
      <div className="adminhead"><h1>Quản trị</h1>
        <nav className="subnav">
          <NavLink to="/quan-tri" end>Tổng quan</NavLink><NavLink to="/quan-tri/nguoi-dung">Người dùng</NavLink>
          <NavLink to="/quan-tri/de">Đề</NavLink><NavLink to="/quan-tri/cuoc-thi">Cuộc thi</NavLink><NavLink to="/quan-tri/bai-nop">Bài nộp</NavLink>
          <NavLink to="/quan-tri/tro-ly">Trợ lý</NavLink><NavLink to="/quan-tri/nhat-ky">Nhật ký</NavLink>
        </nav></div>
      <Routes>
        <Route index element={<Overview />} />
        <Route path="nguoi-dung" element={<Users />} />
        <Route path="de" element={<Problems />} />
        <Route path="de/:slug" element={<ProblemEdit />} />
        <Route path="bai-nop" element={<Subs />} />
        <Route path="cuoc-thi" element={<AdminContests />} />
        <Route path="cuoc-thi/:key" element={<ContestEdit />} />
        <Route path="bai-nop/:id" element={<SubDetail />} />
        <Route path="tro-ly" element={<Assistant />} />
        <Route path="nhat-ky" element={<Audit />} />
      </Routes>
    </div>
  );
}

function useLoad<T>(path: string, deps: any[] = []) {
  const [d, setD] = useState<T | null>(null); const [err, setErr] = useState("");
  const load = () => api<T>(path).then(setD).catch(e => setErr(e.message));
  useEffect(() => { load(); }, [path, ...deps]);
  return { d, err, load, setD };
}

function Overview() {
  const { d, load } = useLoad<any>("/api/admin/overview");
  useEffect(() => { const t = setInterval(load, 10000); return () => clearInterval(t); }, []);
  if (!d) return <Loading />;
  const svc = Object.entries(d.services as Record<string, any>);
  return (<>
    <div className="kpis">
      <Kpi k="Người dùng" v={d.users} s={`+${d.users_7d} trong 7 ngày · ${d.admins} admin`} />
      <Kpi k="Đề công khai" v={d.problems_public} s={`${d.problems_private} riêng tư · ${d.problems_hidden} đã ẩn · ${d.problems_building} đang dựng`} />
      <Kpi k="Bài nộp 24 giờ" v={d.subs_24h} s={`${d.ac_24h} AC`} />
      <Kpi k="Hàng đợi chấm" v={d.queue} s={d.judge_errors_24h ? `${d.judge_errors_24h} lỗi hệ thống trong 24 giờ` : "không có lỗi hệ thống"} warn={d.judge_errors_24h > 0} />
      <Kpi k="Lượt trợ lý hôm nay" v={d.trajectories_today} s={`${d.threads} hội thoại · ${d.model}`} />
    </div>
    <div className="grid2a">
      <HintModels />
      <Invite />
      <div className="card"><div className="ck">Dịch vụ</div>
        {svc.map(([k, v]) => <div key={k} className="svc"><span className={"dotst " + (v.ok ? "ok" : "bad")} />{k}<span className="muted small">{v.ok ? `${v.ms} ms` : v.error}</span></div>)}</div>
      <div className="card"><div className="ck">Kết quả chấm 24 giờ</div>
        {Object.keys(d.verdicts_24h).length ? Object.entries(d.verdicts_24h as Record<string, number>).map(([k, v]) => <div key={k} className="svc"><span className={"v " + k}>{k}</span><span className="mono">{v}</span></div>) : <p className="muted small">Chưa có bài nộp.</p>}</div>
    </div></>);
}
function HintModels() {
  const [d, setD] = useState<any>(null); const [err, setErr] = useState(""); const [busy, setBusy] = useState(false);
  const [stats, setStats] = useState<any>(null);
  const [feedback, setFeedback] = useState<{ enabled: boolean; env_enabled: boolean } | null>(null);
  const [features, setFeatures] = useState<Record<string, { enabled: boolean; env_enabled: boolean }>>({});
  const toggleFeature = async (name: string, enabled: boolean) => {
    setBusy(true); setErr("");
    try { setFeatures(await api("/api/admin/assistant-features", { method: "POST", json: { name, enabled } })); }
    catch (e: any) { setErr(e.message); }
    finally { setBusy(false); }
  };
  const loadStats = () => api("/api/admin/hint-stats").then(setStats).catch(e => setErr(e.message));
  useEffect(() => {
    loadStats();
    api("/api/admin/auto-feedback").then(setFeedback).catch(e => setErr(e.message));
    api("/api/admin/assistant-features").then(setFeatures).catch(e => setErr(e.message));
  }, []);
  const toggleFeedback = async (enabled: boolean) => {
    setBusy(true); setErr("");
    try { setFeedback(await api("/api/admin/auto-feedback", { method: "POST", json: { enabled } })); }
    catch (e: any) { setErr(e.message); }
    finally { setBusy(false); }
  };
  const load = () => api("/api/admin/hint-models").then(setD).catch(e => setErr(e.message));
  useEffect(() => { load(); const t = setInterval(load, 8000); return () => clearInterval(t); }, []);
  const pick = async (id: string) => { setBusy(true); setErr(""); try { setD(await api("/api/admin/hint-models", { method: "POST", json: { model: id } })); } catch (e: any) { setErr(e.message); } finally { setBusy(false); } };
  if (!d) return <div className="card"><div className="ck">Model sinh gợi ý</div>{err && <p className="err">{err}</p>}</div>;
  return <div className="card"><div className="ck">Model sinh gợi ý (nút Gợi ý 1–3)</div>
    {d.choices.map((c: any) => <label key={c.id} className="hintopt">
      <input type="radio" name="hintmodel" checked={d.current === c.id} disabled={busy} onChange={() => pick(c.id)} />
      <span><b>{c.label}</b>{c.hf && <div className="small muted mono">{c.hf}</div>}</span>
      <span className={"v " + (c.ready ? "AC" : c.loading ? "TLE" : "")}>{c.ready ? "sẵn sàng" : c.loading ? "đang nạp" : "chưa nạp"}</span></label>)}
    {err && <p className="err">{err}</p>}
    {d.m3_loading && <p className="small muted" role="status">{loadingHint}</p>}
    {feedback && <label className="hintopt">
      <input type="checkbox" checked={feedback.enabled} disabled={busy || !feedback.env_enabled}
        onChange={e => toggleFeedback(e.target.checked)} />
      Phản hồi tự động sau khi nộp bài
      {!feedback.env_enabled && <span className="small muted">Đã tắt qua cấu hình máy chủ</span>}
    </label>}
    {Object.entries({ text_hint_routing: "Hỏi đáp dựa trên gợi ý M3", approach_hint: "Hướng giải cho người học", quality: "Ước lượng chất lượng code theo Barem v1.5", xai_explain: "Vì sao có gợi ý này?" })
      .map(([name, label]) => features[name] && <label key={name} className="hintopt">
        <input type="checkbox" checked={features[name].enabled} disabled={busy || !features[name].env_enabled}
          onChange={e => toggleFeature(name, e.target.checked)} />
        {label}
        {!features[name].env_enabled && <span className="small muted">Đã tắt qua cấu hình máy chủ</span>}
      </label>)}
    <h3>Nguồn gợi ý trong 7 ngày qua</h3>
    <button className="btn ghost small" onClick={loadStats}>Cập nhật số đếm</button>
    {stats && <>
      {Object.keys(stats.served_by).length === 0 && <p className="small muted">Chưa có dữ liệu nguồn gợi ý.</p>}
      {[
        { title: "Nguồn trả lời", counts: stats.served_by, labels: hintLabels },
        { title: "Lý do chuyển hoặc thiếu bằng chứng", counts: stats.fallback_reason, labels: hintReasons },
      ].map(({ title, counts, labels }) => Object.keys(counts).length > 0 &&
        <div key={title}><b className="small">{title}</b>
          <ul className="small">{Object.entries(counts).map(([key, n]) => <li key={key}>{labels[key] || key} · {String(n)}</li>)}</ul>
        </div>)}
      {stats.truncated && <p className="small muted">Số đếm chỉ gồm tối đa 1 MiB cuối mỗi tệp nhật ký theo ngày.</p>}
    </>}
    {!!d.log?.length && <pre className="out swlog">{d.log.join("\n")}</pre>}
    <p className="small muted">Log đầy đủ trên gpu3: <code>~/guidelet-oj/data/hint-switch.log</code>. A6000 chỉ đủ VRAM cho một model M2 mỗi lúc; chọn model khác sẽ nạp lại khoảng 2–3 phút. Khi model chưa sẵn sàng, nút Gợi ý tự dùng trợ lý chung.</p>
  </div>;
}

function Invite() {
  const [d, setD] = useState<{ code: string; required: boolean } | null>(null); const [copied, setCopied] = useState(false);
  useEffect(() => { api("/api/admin/invite").then(setD).catch(() => {}); }, []);
  const set = (body: any) => api("/api/admin/invite", { method: "POST", json: body }).then(setD);
  if (!d) return <div className="card"><div className="ck">Mã mời đăng ký</div></div>;
  const link = d.code ? `${location.origin}/dang-nhap?moi=${d.code}` : "";
  const copy = () => navigator.clipboard?.writeText(link).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }).catch(() => {});
  return <div className="card"><div className="ck">Mã mời đăng ký</div>
    {d.code ? <><div className="big mono" style={{ fontSize: 22 }}>{d.code}</div>
      <div className="small muted" style={{ wordBreak: "break-all" }}>{link}</div>
      <div className="actions"><button className="btn small" onClick={copy}>{copied ? "Đã chép liên kết" : "Chép liên kết mời"}</button>
        <button className="btn small" onClick={() => set({ regenerate: true })}>Đổi mã mới</button>
        <label className="small"><input type="checkbox" checked={d.required} onChange={e => set({ required: e.target.checked })} /> Bắt buộc mã mời</label></div>
      <p className="small muted">Đổi mã không ảnh hưởng tài khoản đã có. Bỏ “bắt buộc” thì ai có liên kết trang web cũng đăng ký được.</p></>
      : <button className="btn primary" onClick={() => set({ regenerate: true })}>Tạo mã mời</button>}
  </div>;
}

function Kpi({ k, v, s, warn }: { k: string; v: any; s: string; warn?: boolean }) {
  return <div className={"card kpi " + (warn ? "warn" : "")}><div className="ck">{k}</div><div className="big">{v}</div><div className="small muted">{s}</div></div>;
}

function Users() {
  const { me } = useApp();
  const { d, load } = useLoad<any[]>("/api/admin/users");
  const [msg, setMsg] = useState<{ user: string; pw?: string; err?: string } | null>(null);
  const patch = (id: string, body: any) => api(`/api/admin/users/${id}`, { method: "PATCH", json: body }).then(load).catch(e => setMsg({ user: "", err: e.message }));
  const l = useList(d, (u: any) => `${u.username} ${u.display_name} ${u.role} ${u.level_name || ""} ${u.active ? "hoạt động" : "bị khoá"}`, { key: "ausers" });
  const reset = async (u: any) => { try { const r = await api(`/api/admin/users/${u.id}/reset-password`, { method: "POST" }); setMsg({ user: u.username, pw: r.temporary_password }); load(); } catch (e: any) { setMsg({ user: "", err: e.message }); } };
  if (!d) return <Loading />;
  return (<>
    {msg?.err && <p className="err">{msg.err}</p>}
    {msg?.pw && <div className="banner">Mật khẩu tạm của <b>{msg.user}</b>: <code>{msg.pw}</code>. Chỉ hiện một lần; gửi riêng cho người dùng. Họ phải đổi mật khẩu khi đăng nhập. <button className="lnk" onClick={() => setMsg(null)}>Đóng</button></div>}
    <ListSearch l={l} placeholder="Tìm tài khoản, tên, vai trò…" />
    <div className="tbl"><table className="t"><thead><tr><th>Tài khoản</th><th>Cấp độ</th><th>Vai trò</th><th>Trạng thái</th><th>Đã giải</th><th>Bài nộp</th><th>Nộp gần nhất</th><th>Dữ liệu huấn luyện</th><th></th></tr></thead><tbody>
      {l.shown.map((u: any) => <tr key={u.id}><td><b>{u.username}</b><div className="small muted">{u.display_name} · tạo {ago(u.created_at)}</div></td>
        <td style={{ whiteSpace: "nowrap" }}>{u.level_obs >= 5 ? <><b>{u.level}</b> <span className="small">{u.level_name}</span><div className="small muted">θ {u.theta} ± {u.theta_sd}</div></> : <span className="small muted">Chưa xếp cấp</span>}<div className="small muted">{u.level_obs} lượt nộp</div></td>
        <td><select value={u.role} disabled={u.id === me?.id} onChange={e => patch(u.id, { role: e.target.value })} aria-label="Vai trò"><option>USER</option><option>ADMIN</option></select></td>
        <td>{u.active ? <span className="v AC">hoạt động</span> : <span className="v WA">bị khoá</span>}{u.must_change_password && <div className="small muted">chờ đổi mật khẩu</div>}</td>
        <td className="n">{u.solved}</td><td className="n">{u.submissions}</td><td className="small muted">{u.last_submission ? ago(u.last_submission) : "—"}</td>
        <td className="small">{u.consent_training ? "đồng ý" : "không"}</td>
        <td style={{ whiteSpace: "nowrap" }}>{u.id !== me?.id && <><button className="btn small" onClick={() => patch(u.id, { active: !u.active })}>{u.active ? "Khoá" : "Mở khoá"}</button>{" "}
          <button className="btn small" onClick={() => reset(u)}>Đặt lại mật khẩu</button></>}
          {" "}<Link className="small" to={`/quan-tri/bai-nop?user=${u.username}`}>bài nộp</Link> · <Link className="small" to={`/u/${u.username}`}>hồ sơ</Link></td></tr>)}
    </tbody></table></div><ListPager l={l} /></>);
}

function Problems() {
  const { d } = useLoad<any[]>("/api/admin/problems"); const nav = useNavigate();
  const [q, setQ] = useState(""); const [vis, setVis] = useState("all");
  const rows = (d || []).filter(p => (vis === "all" || p.visibility === vis || (vis === "issue" && (!p.has_reference || !p.translated || p.status !== "ready"))) &&
    (!q || (p.slug + p.title + (p.owner || "")).toLowerCase().includes(q.toLowerCase())));
  const l = useList(rows, () => "", { key: "aprobs" });
  if (!d) return <Loading />;
  return (<>
    <div className="toolbar"><input className="search" style={{ maxWidth: 320 }} placeholder="Tìm mã, tên, người tạo…" value={q} onChange={e => setQ(e.target.value)} aria-label="Tìm đề" />
      <div className="seg" style={{ width: 460 }}>{[["all", "Tất cả"], ["public", "Công khai"], ["private", "Riêng tư"], ["hidden", "Đã ẩn"], ["issue", "Cần xem"]].map(([k, l]) =>
        <button key={k} className={vis === k ? "on" : ""} onClick={() => setVis(k)}>{l}</button>)}</div><span className="muted small">{rows.length} đề</span></div>
    <div className="tbl"><table className="t"><thead><tr><th>Mã</th><th>Tên</th><th>Độ khó</th><th>Hiển thị</th><th>Trạng thái</th><th>Test</th><th>Nộp / AC</th><th>Người tạo</th></tr></thead><tbody>
      {l.shown.map(p => <tr key={p.slug} className="click" onClick={() => nav(`/quan-tri/de/${p.slug}`)}>
        <td className="mono small">{p.slug}</td><td>{p.title}{!p.translated && <span className="tagchip"> · chưa dịch</span>}</td>
        <td><span className={"df " + diffClass(p.rating)}>{p.rating || "?"}</span></td><td className="small">{{ public: "công khai", private: "riêng tư", hidden: "đã ẩn" }[p.visibility as string]}</td>
        <td className="small">{p.status === "ready" ? <span className="v AC">sẵn sàng</span> : p.status === "building" ? <span className="v TLE">đang dựng</span> : <span className="v">nháp</span>}{!p.has_reference && <div className="small muted">chưa có lời giải</div>}</td>
        <td className="n">{p.n_tests}</td><td className="n">{p.submissions} / {p.ac}</td><td className="small">{p.owner || "kho"}</td></tr>)}
    </tbody></table></div><ListPager l={l} /></>);
}

function ProblemEdit() {
  const { slug = "" } = useParams();
  const { d, load, setD } = useLoad<any>(`/api/admin/problems/${slug}`);
  const [tab, setTab] = useState<"info" | "vi" | "en" | "tests" | "ref">("info");
  const [msg, setMsg] = useState(""); const [busy, setBusy] = useState(""); const [view, setView] = useState<any>(null);
  const [newIn, setNewIn] = useState(""); const [newOut, setNewOut] = useState("");
  const lt = useList(d?.tests, (x: any) => `${x.ordinal} ${x.input_head} ${x.output_head}`, { key: "atests" });
  if (!d) return <Loading />;
  const set = (k: string, v: any) => setD({ ...d, [k]: v });
  const setSt = (lang: string, k: string, v: string) => setD({ ...d, statement: { ...d.statement, [lang]: { ...(d.statement[lang] || {}), [k]: v } } });
  const act = async (label: string, f: () => Promise<any>) => { setBusy(label); setMsg(""); try { const r = await f(); setMsg(typeof r === "string" ? r : "Đã lưu"); load(); } catch (e: any) { setMsg("Lỗi: " + e.message); } finally { setBusy(""); } };
  const save = () => act("save", () => api(`/api/admin/problems/${slug}`, { method: "PATCH", json: {
    title_vi: d.title_vi, title_en: d.title_en, statement: d.statement, samples: d.samples, tags: d.tags, rating: d.rating ? +d.rating : null,
    time_limit_ms: +d.time_limit_ms, memory_limit_mb: +d.memory_limit_mb, checker: d.checker, visibility: d.visibility, source_note: d.source_note,
    ref_language: d.ref_language, ref_source: d.ref_source } }));
  return (<>
    <div className="toolbar"><Link to="/quan-tri/de">← Danh sách đề</Link><h2 style={{ margin: 0 }}>{d.slug} · {d.title}</h2>
      <Link className="btn" to={`/bai/${d.slug}`}>Xem như người dùng</Link>
      <button className="btn primary" disabled={!!busy} onClick={save}>{busy === "save" ? "Đang lưu…" : "Lưu thay đổi"}</button></div>
    {msg && <div className={"banner " + (msg.startsWith("Lỗi") ? "" : "info")}>{msg}</div>}
    <div className="tabs line">{([["info", "Thông tin"], ["vi", "Đề tiếng Việt"], ["en", "Đề tiếng Anh"], ["tests", `Test (${d.n_tests})`], ["ref", "Lời giải tham chiếu"]] as const).map(([k, l]) =>
      <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{l}</button>)}</div>
    {tab === "info" && <div className="formgrid">
      <div className="field"><label htmlFor="tv">Tên tiếng Việt</label><input id="tv" value={d.title_vi || ""} onChange={e => set("title_vi", e.target.value)} /></div>
      <div className="field"><label htmlFor="te">Tên tiếng Anh</label><input id="te" value={d.title_en || ""} onChange={e => set("title_en", e.target.value)} /></div>
      <div className="field"><label htmlFor="rt">Độ khó</label><input id="rt" type="number" value={d.rating || ""} onChange={e => set("rating", e.target.value)} /></div>
      <div className="field"><label htmlFor="tg">Thẻ chủ đề (phân cách bằng dấu phẩy)</label><input id="tg" value={(d.tags || []).join(", ")} onChange={e => set("tags", e.target.value.split(",").map((x: string) => x.trim()).filter(Boolean))} /></div>
      <div className="field"><label htmlFor="tl">Giới hạn thời gian (ms)</label><input id="tl" type="number" value={d.time_limit_ms} onChange={e => set("time_limit_ms", e.target.value)} /></div>
      <div className="field"><label htmlFor="ml">Giới hạn bộ nhớ (MB)</label><input id="ml" type="number" value={d.memory_limit_mb} onChange={e => set("memory_limit_mb", e.target.value)} /></div>
      <div className="field"><label htmlFor="ck">Cách so output</label><select id="ck" value={d.checker} onChange={e => set("checker", e.target.value)}><option value="TOKEN">Theo token</option><option value="EXACT">Chính xác</option><option value="CASE_INSENSITIVE_TOKEN">Token, không phân biệt hoa thường</option></select></div>
      <div className="field"><label htmlFor="vs">Hiển thị</label><select id="vs" value={d.visibility} onChange={e => set("visibility", e.target.value)}><option value="public">Công khai</option><option value="private">Riêng tư (chỉ người tạo)</option><option value="hidden">Ẩn</option></select></div>
      <div className="field" style={{ gridColumn: "1/-1" }}><label htmlFor="sn">Ghi chú nguồn</label><input id="sn" value={d.source_note || ""} onChange={e => set("source_note", e.target.value)} /></div>
      <div className="small muted" style={{ gridColumn: "1/-1" }}>Người tạo: {d.owner || "kho đề"} · loại: {d.source_kind} · {d.license} · {d.status_note}</div>
      <div className="actions" style={{ gridColumn: "1/-1" }}>
        <button className="btn" disabled={!!busy} onClick={() => act("ref", async () => { const r = await api(`/api/admin/problems/${slug}/check-reference`, { method: "POST" }); return r.compile_error ? "Lời giải tham chiếu lỗi biên dịch" : `Lời giải tham chiếu: AC ${r.ac}/${r.total} test, chậm nhất ${r.max_ms} ms${r.bad.length ? ` · sai ở test ${r.bad.map((x: any) => x.test).join(", ")}` : ""}`; })}>{busy === "ref" ? "Đang chấm…" : "Chấm lời giải tham chiếu"}</button>
        <button className="btn" disabled={!!busy} onClick={() => act("rj", async () => `Đã xếp ${(await api(`/api/admin/problems/${slug}/rejudge`, { method: "POST" })).queued} bài nộp để chấm lại`)}>Chấm lại mọi bài nộp</button>
        <button className="btn" disabled={!!busy} onClick={() => act("rb", async () => { await api(`/api/admin/problems/${slug}/rebuild`, { method: "POST" }); return "Đang dựng lại bộ test bằng testgen (3–8 phút)"; })}>Dựng lại bộ test</button>
        <button className="btn" disabled={!!busy || d.visibility === "hidden"} onClick={() => act("ar", async () => { await api(`/api/admin/problems/${slug}`, { method: "DELETE" }); return "Đã ẩn đề và lưu bản sao vào data/aside"; })}>Ẩn và lưu trữ</button>
      </div></div>}
    {(tab === "vi" || tab === "en") && <div className="split2">
      <div>{["legend", "input", "output", "note"].map(k => <div className="field" key={k}><label>{{ legend: "Nội dung", input: "Dữ liệu vào", output: "Kết quả", note: "Ghi chú" }[k]}</label>
        <textarea rows={k === "legend" ? 8 : 4} value={(d.statement[tab] || {})[k] || ""} onChange={e => setSt(tab, k, e.target.value)} /></div>)}
        {tab === "vi" && (d.samples || []).map((s: any, i: number) => <div key={i} style={{ display: "flex", gap: 8 }}>
          <div className="field" style={{ flex: 1 }}><label>Ví dụ {i + 1} · vào</label><textarea className="mono" value={s.input} onChange={e => { const x = [...d.samples]; x[i] = { ...s, input: e.target.value }; set("samples", x); }} /></div>
          <div className="field" style={{ flex: 1 }}><label>ra</label><textarea className="mono" value={s.output} onChange={e => { const x = [...d.samples]; x[i] = { ...s, output: e.target.value }; set("samples", x); }} /></div></div>)}</div>
      <div className="card preview"><div className="ck">Xem trước</div><Md text={(d.statement[tab] || {}).legend || ""} /><div className="sh">Dữ liệu vào</div><Md text={(d.statement[tab] || {}).input || ""} /><div className="sh">Kết quả</div><Md text={(d.statement[tab] || {}).output || ""} /></div></div>}
    {tab === "tests" && <div className="split2">
      <div style={{ minWidth: 0 }}><ListSearch l={lt} placeholder="Tìm số test, nội dung…" />
      <div className="tbl"><table className="t"><thead><tr><th>#</th><th>Input</th><th>Output</th><th></th></tr></thead><tbody>
        {lt.shown.map((t: any) => <tr key={t.ordinal}><td className="n">{t.ordinal}</td><td><code className="clip">{t.input_head}</code><div className="small muted">{(t.input_size / 1024).toFixed(1)} KB</div></td>
          <td><code className="clip">{t.output_head}</code></td>
          <td style={{ whiteSpace: "nowrap" }}><button className="lnk" onClick={() => api(`/api/admin/problems/${slug}/tests/${t.ordinal}`).then(setView)}>Xem</button>{" · "}
            <button className="lnk" onClick={() => act("dt", async () => { await api(`/api/admin/problems/${slug}/tests/${t.ordinal}`, { method: "DELETE" }); return `Đã xoá test ${t.ordinal} (bản sao ở data/aside)`; })}>Xoá</button></td></tr>)}</tbody></table></div><ListPager l={lt} /></div>
      <div className="side">
        {view && <div className="card"><div className="ck">Test {view.ordinal}{view.truncated ? " (đã cắt bớt)" : ""}</div><div className="small muted">Input</div><pre className="out">{view.input}</pre><div className="small muted">Output</div><pre className="out">{view.output}</pre></div>}
        <div className="card"><div className="ck">Thêm test</div>
          <div className="field"><label htmlFor="ni">Input</label><textarea id="ni" className="mono" value={newIn} onChange={e => setNewIn(e.target.value)} /></div>
          <div className="field"><label htmlFor="no">Output (để trống: sinh bằng lời giải tham chiếu)</label><textarea id="no" className="mono" value={newOut} onChange={e => setNewOut(e.target.value)} /></div>
          <button className="btn primary" disabled={!newIn.trim() || !!busy} onClick={() => act("nt", async () => { const r = await api(`/api/admin/problems/${slug}/tests`, { method: "POST", json: { input: newIn, output: newOut || null } }); setNewIn(""); setNewOut(""); return `Đã thêm test ${r.ordinal}`; })}>Thêm test</button></div></div></div>}
    {tab === "ref" && <div><div className="toolbar"><select value={d.ref_language || "cpp17"} onChange={e => set("ref_language", e.target.value)} aria-label="Ngôn ngữ lời giải">{Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}</select>
      <span className="small muted">Lời giải này ẩn với người dùng; trợ lý dùng để tìm phản ví dụ.</span></div>
      <div className="card" style={{ padding: 0, height: 480, overflow: "hidden" }}><Editor height="100%" language={LANGS[d.ref_language || "cpp17"]?.monaco} value={d.ref_source || ""} onChange={v => set("ref_source", v || "")} theme={dark() ? "vs-dark" : "light"} options={{ minimap: { enabled: false }, fontSize: 13 }} /></div></div>}
  </>);
}

function Subs() {
  const params = new URLSearchParams(location.search);
  const [f, setF] = useState({ user: params.get("user") || "", problem: params.get("problem") || "", verdict: "" });
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v) as any).toString();
  const { d } = useLoad<any[]>(`/api/admin/submissions?${qs}`, []); const nav = useNavigate();
  const l = useList(d, (s: any) => `${s.user} ${s.problem_slug} ${s.problem_title} ${s.verdict || s.status} ${s.language}`, { key: "asubs" });
  return (<>
    <div className="toolbar">
      <input className="search" style={{ maxWidth: 180 }} placeholder="Người nộp" value={f.user} onChange={e => setF({ ...f, user: e.target.value })} aria-label="Người nộp" />
      <input className="search" style={{ maxWidth: 180 }} placeholder="Mã đề" value={f.problem} onChange={e => setF({ ...f, problem: e.target.value })} aria-label="Mã đề" />
      <select value={f.verdict} onChange={e => setF({ ...f, verdict: e.target.value })} aria-label="Kết quả"><option value="">Mọi kết quả</option>{["AC", "WA", "TLE", "MLE", "RE", "CE", "IE"].map(v => <option key={v}>{v}</option>)}</select></div>
    {!d ? <Loading /> : !d.length ? <Empty title="Không có bài nộp khớp bộ lọc" /> :
    <><ListSearch l={l} placeholder="Lọc nhanh trong kết quả…" />
    <div className="tbl"><table className="t"><thead><tr><th>Lúc</th><th>Người nộp</th><th>Đề</th><th>Ngôn ngữ</th><th>Kết quả</th><th>Thời gian</th></tr></thead><tbody>
      {l.shown.map((s: any) => <tr key={s.id} className="click" onClick={() => nav(`/quan-tri/bai-nop/${s.id}`)}><td className="small muted">{ago(s.created_at)}</td><td>{s.user}</td>
        <td>{s.problem_slug} · {s.problem_title}</td><td className="small">{LANGS[s.language]?.label}</td>
        <td><span className={"v " + (s.verdict || "")}>{s.verdict || s.status}</span> <span className="small muted">{s.passed}/{s.total}</span></td><td className="n small">{s.max_ms} ms</td></tr>)}</tbody></table></div><ListPager l={l} /></>}</>);
}

function SubDetail() {
  const { id = "" } = useParams(); const { d, load } = useLoad<any>(`/api/admin/submissions/${id}`); const [msg, setMsg] = useState("");
  if (!d) return <Loading />;
  return (<>
    <div className="toolbar"><Link to="/quan-tri/bai-nop">← Bài nộp</Link><span className={"v big " + (d.verdict || "")}>{d.verdict || d.status}</span>
      <b>{d.user} · {d.problem_slug} · {d.passed}/{d.total}</b><span className="muted small">{when(d.created_at)}</span>
      <button className="btn" onClick={() => api(`/api/admin/submissions/${id}/rejudge`, { method: "POST" }).then(() => { setMsg("Đã xếp chấm lại"); setTimeout(load, 3000); })}>Chấm lại</button>{msg && <span className="small">{msg}</span>}</div>
    {d.error && <p className="err">{d.error}</p>}{d.compile_error && <pre className="out">{d.compile_error}</pre>}
    {d.feedback?.hint && d.feedback?.served_by && <HintCredit source={{ ...d.feedback, label: hintLabels[d.feedback.served_by] || d.feedback.served_by }} />}
    <div className="split2"><div className="tbl"><table className="t"><thead><tr><th>Test</th><th>Kết quả</th><th>Thời gian</th><th>Bộ nhớ</th></tr></thead><tbody>
      {(d.results || []).map((r: any) => <tr key={r.test}><td className="n">{r.test}</td><td><span className={"v " + r.verdict}>{r.verdict}</span></td><td className="n">{r.ms} ms</td><td className="n">{(r.kb / 1024).toFixed(1)} MB</td></tr>)}</tbody></table></div>
      <div className="card" style={{ padding: 0, height: 520, overflow: "hidden" }}><Editor height="100%" language={LANGS[d.language]?.monaco} value={d.source} theme={dark() ? "vs-dark" : "light"} options={{ readOnly: true, minimap: { enabled: false }, fontSize: 13 }} /></div></div></>);
}

function Assistant() {
  const [tab, setTab] = useState<"threads" | "traj">("threads");
  const th = useLoad<any[]>("/api/admin/threads");
  const [day, setDay] = useState(""); const [blocked, setBlocked] = useState(false);
  const tj = useLoad<any>(`/api/admin/trajectories?${day ? `day=${day}&` : ""}blocked=${blocked}`, []);
  const [open, setOpen] = useState<any>(null);
  const lt = useList(th.d, (t: any) => `${t.user} ${t.problem || ""} ${t.title} ${t.last || ""}`, { key: "athreads" });
  const lj = useList(tj.d?.items, (t: any) => `${t.problem} ${t.mode} ${t.tools.join(" ")} ${t.answer}`, { key: "atraj" });
  return (<>
    <div className="toolbar"><div className="seg" style={{ width: 300 }}><button className={tab === "threads" ? "on" : ""} onClick={() => setTab("threads")}>Hội thoại</button><button className={tab === "traj" ? "on" : ""} onClick={() => setTab("traj")}>Trajectory</button></div>
      {tab === "traj" && tj.d && <><select value={tj.d.day} onChange={e => setDay(e.target.value)} aria-label="Ngày">{tj.d.days.map((x: string) => <option key={x}>{x}</option>)}</select>
        <label className="small"><input type="checkbox" checked={blocked} onChange={e => setBlocked(e.target.checked)} /> chỉ lượt bị guard chặn</label></>}</div>
    {tab === "threads" && (!th.d ? <Loading /> : !th.d.length ? <Empty title="Chưa có hội thoại" /> : <div className="split2 admsplit">
      <div style={{ minWidth: 0 }}><ListSearch l={lt} placeholder="Tìm người dùng, đề, nội dung…" />
      <div className="tbl"><table className="t"><thead><tr><th>Người dùng</th><th>Đề</th><th>Tin</th><th>Gợi ý</th><th>Cập nhật</th></tr></thead><tbody>
        {lt.shown.map((t: any) => <tr key={t.id} className={"click " + (open?.id === t.id ? "sel" : "")} onClick={() => api(`/api/admin/threads/${t.id}`).then(setOpen)}><td>{t.user}</td>
          <td>{t.kind === "home" ? <span className="tagchip">Guidelet AI</span> : <span className="mono small">{t.problem}</span>} {t.title}<div className="small muted">{t.last}</div></td>
          <td className="n">{t.messages}</td><td className="n">{t.hint_level}</td><td className="small muted">{ago(t.updated_at)}</td></tr>)}</tbody></table></div><ListPager l={lt} /></div>
      <div>{open ? <div className="chat">{open.messages.map((m: any, i: number) => m.role === "user" ? <div key={i} className="msg user">{m.content}</div> :
        <div key={i}>{!!m.tools?.length && <div className="tools">{m.tools.map((t: any, j: number) => <div key={j}><span className="ok">✓</span>{t.name} · {t.summary}</div>)}</div>}<div className="msg assistant"><Md text={m.content} /></div></div>)}</div>
        : <Empty title="Chọn một hội thoại để xem" />}</div></div>)}
    {tab === "traj" && (!tj.d ? <Loading /> : !tj.d.items.length ? <Empty title="Không có trajectory" /> :
      <><ListSearch l={lj} placeholder="Tìm đề, tool, câu trả lời…" />
      <div className="tbl"><table className="t"><thead><tr><th>Lúc</th><th>Đề</th><th>Chế độ</th><th>Bước</th><th>Tool</th><th>Thời gian</th><th>Guard</th><th>Câu trả lời</th></tr></thead><tbody>
        {lj.shown.map((t: any) => <tr key={t.id}><td className="small muted">{when(t.at)}</td><td>{t.problem}</td><td className="small">{t.mode}</td><td className="n">{t.steps}</td>
          <td className="small">{t.tools.join(", ") || "—"}</td><td className="n small">{(t.wall_ms / 1000).toFixed(1)} s</td><td>{t.blocked ? <span className="v WA">chặn</span> : ""}</td>
          <td className="small" style={{ maxWidth: 360 }}>{t.answer}{!t.consent && <div className="muted">· không dùng để huấn luyện</div>}</td></tr>)}</tbody></table></div><ListPager l={lj} /></>)}
  </>);
}

function Audit() {
  const { d } = useLoad<any[]>("/api/admin/audit");
  const l = useList(d, (a: any) => `${a.actor} ${a.action} ${a.target} ${JSON.stringify(a.detail || {})}`, { key: "audit" });
  if (!d) return <Loading />;
  if (!d.length) return <Empty title="Chưa có thao tác quản trị nào" />;
  return <><ListSearch l={l} placeholder="Tìm người làm, thao tác, đối tượng…" /><div className="tbl"><table className="t"><thead><tr><th>Lúc</th><th>Người làm</th><th>Thao tác</th><th>Đối tượng</th><th>Chi tiết</th></tr></thead><tbody>
    {l.shown.map((a: any, i: number) => <tr key={i}><td className="small muted">{when(a.at)}</td><td>{a.actor}</td><td className="mono small">{a.action}</td><td>{a.target}</td><td className="small mono">{Object.keys(a.detail || {}).length ? JSON.stringify(a.detail) : ""}</td></tr>)}</tbody></table></div><ListPager l={l} /></>;
}

const toLocal = (s: number) => { const d = new Date(s * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
const fromLocal = (v: string) => new Date(v).getTime() / 1000;

function AdminContests() {
  const { d } = useLoad<any[]>("/api/contests"); const nav = useNavigate();
  const l = useList(d, (c: any) => `${c.key} ${c.name} ${c.phase}`, { key: "acontests" });
  if (!d) return <Loading />;
  return (<>
    <ListSearch l={l} placeholder="Tìm mã, tên cuộc thi…"><Link className="btn primary" to="/quan-tri/cuoc-thi/moi">＋ Tạo cuộc thi</Link></ListSearch>
    {!d.length ? <Empty title="Chưa có cuộc thi" /> : <>
    <div className="tbl"><table className="t"><thead><tr><th>Mã</th><th>Tên</th><th>Bắt đầu</th><th>Kết thúc</th><th>Thể thức</th><th>Hiển thị</th><th>Người đăng ký</th><th>Trạng thái</th></tr></thead><tbody>
      {l.shown.map((c: any) => <tr key={c.key} className="click" onClick={() => nav(`/quan-tri/cuoc-thi/${c.key}`)}>
        <td className="mono small">{c.key}</td><td>{c.name}</td><td className="small">{when(c.start_at)}</td><td className="small">{when(c.end_at)}</td>
        <td className="small">{c.format.toUpperCase()}</td><td className="small">{c.is_public ? "công khai" : "riêng tư"}</td><td className="n">{c.participants}</td>
        <td><span className={"phase " + c.phase}>{{ upcoming: "Sắp diễn ra", running: "Đang diễn ra", ended: "Đã kết thúc" }[c.phase as string]}</span></td></tr>)}
    </tbody></table></div><ListPager l={l} /></>}</>);
}

function ContestEdit() {
  const { key = "" } = useParams(); const isNew = key === "moi"; const nav = useNavigate();
  const blank = () => { const s = Math.ceil(Date.now() / 3600000 + 24) * 3600; return { key: "", name: "", description: "", start_at: s, end_at: s + 7200, format: "icpc", is_public: true, rated: false, problems: [] as any[] }; };
  const [c, setC] = useState<any>(isNew ? blank() : null); const [msg, setMsg] = useState(""); const [busy, setBusy] = useState(false);
  const [add, setAdd] = useState("");
  const { d: probs } = useLoad<any[]>("/api/admin/problems");
  useEffect(() => { if (!isNew) api(`/api/admin/contests/${key}`).then(setC).catch(e => setMsg("Lỗi: " + e.message)); }, [key]);
  if (!c) return msg ? <p className="err">{msg}</p> : <Loading />;
  const set = (k: string, v: any) => setC({ ...c, [k]: v });
  const save = async () => { setBusy(true); setMsg("");
    try { const r = await api(isNew ? "/api/admin/contests" : `/api/admin/contests/${key}`, { method: isNew ? "POST" : "PUT", json: c });
      setMsg("Đã lưu"); if (isNew || r.key !== key) nav(`/quan-tri/cuoc-thi/${r.key}`, { replace: true }); }
    catch (e: any) { setMsg("Lỗi: " + e.message); } finally { setBusy(false); } };
  const del = async () => { try { await api(`/api/admin/contests/${key}`, { method: "DELETE" }); nav("/quan-tri/cuoc-thi"); } catch (e: any) { setMsg("Lỗi: " + e.message); } };
  const move = (i: number, j: number) => { const x = [...c.problems]; if (j < 0 || j >= x.length) return; [x[i], x[j]] = [x[j], x[i]]; set("problems", x); };
  const options = (probs || []).filter((p: any) => p.status === "ready" && !c.problems.some((x: any) => x.slug === p.slug));
  const addSlug = () => { const p = (probs || []).find((x: any) => x.slug === add.trim()); if (!p) { setMsg("Không có đề " + add); return; }
    set("problems", [...c.problems, { slug: p.slug, title: p.title, points: 100 }]); setAdd(""); };
  return (<>
    <div className="toolbar"><Link to="/quan-tri/cuoc-thi">← Cuộc thi</Link><h2 style={{ margin: 0 }}>{isNew ? "Tạo cuộc thi" : c.name}</h2>
      {!isNew && <Link className="btn" to={`/cuoc-thi/${key}`}>Xem trang cuộc thi</Link>}
      <button className="btn primary" disabled={busy} onClick={save}>{busy ? "Đang lưu…" : "Lưu"}</button></div>
    {msg && <div className={"banner " + (msg.startsWith("Lỗi") ? "" : "info")}>{msg}</div>}
    <div className="formgrid">
      <div className="field"><label htmlFor="ck">Mã (dùng trong đường dẫn)</label><input id="ck" value={c.key} placeholder="vd: tuan-1" onChange={e => set("key", e.target.value.toLowerCase())} /></div>
      <div className="field"><label htmlFor="cn">Tên cuộc thi</label><input id="cn" value={c.name} onChange={e => set("name", e.target.value)} /></div>
      <div className="field"><label htmlFor="cs">Bắt đầu</label><input id="cs" type="datetime-local" value={toLocal(c.start_at)} onChange={e => set("start_at", fromLocal(e.target.value))} /></div>
      <div className="field"><label htmlFor="ce">Kết thúc</label><input id="ce" type="datetime-local" value={toLocal(c.end_at)} onChange={e => set("end_at", fromLocal(e.target.value))} /></div>
      <div className="field"><label htmlFor="cf">Thể thức</label><select id="cf" value={c.format} onChange={e => set("format", e.target.value)}><option value="icpc">ICPC: số bài đúng, phạt thời gian</option><option value="ioi">IOI: điểm theo test</option></select></div>
      <div className="field"><label>Tuỳ chọn</label><label className="small"><input type="checkbox" checked={c.is_public} onChange={e => set("is_public", e.target.checked)} /> Công khai</label>
        <label className="small"><input type="checkbox" checked={c.rated} onChange={e => set("rated", e.target.checked)} /> Tính điểm xếp hạng</label></div>
      <div className="field" style={{ gridColumn: "1/-1" }}><label htmlFor="cd">Mô tả (Markdown)</label><textarea id="cd" rows={5} value={c.description} onChange={e => set("description", e.target.value)} /></div>
    </div>
    <h3>Đề bài</h3>
    <p className="small muted">Đề ẩn (visibility “Ẩn”) sẽ chỉ hiện với mọi người khi cuộc thi bắt đầu. Chỉ chọn được đề đã có bộ test.</p>
    <div className="tbl"><table className="t"><thead><tr><th>Bài</th><th>Mã đề</th><th>Tên</th><th>Điểm (IOI)</th><th></th></tr></thead><tbody>
      {c.problems.map((p: any, i: number) => <tr key={p.slug}><td className="mono"><b>{String.fromCharCode(65 + i)}</b></td><td className="mono small">{p.slug}</td><td>{p.title}</td>
        <td><input type="number" style={{ width: 90 }} value={p.points} onChange={e => { const x = [...c.problems]; x[i] = { ...p, points: +e.target.value }; set("problems", x); }} /></td>
        <td style={{ whiteSpace: "nowrap" }}><button className="lnk" onClick={() => move(i, i - 1)}>↑</button> <button className="lnk" onClick={() => move(i, i + 1)}>↓</button> · <button className="lnk" onClick={() => set("problems", c.problems.filter((_: any, j: number) => j !== i))}>Bỏ</button></td></tr>)}
      {!c.problems.length && <tr><td colSpan={5} className="muted small">Chưa có đề</td></tr>}
    </tbody></table></div>
    <div className="toolbar" style={{ marginTop: 8 }}>
      <input className="search" list="cprobs" style={{ maxWidth: 320 }} placeholder="Gõ mã đề để thêm…" value={add} onChange={e => setAdd(e.target.value)} onKeyDown={e => e.key === "Enter" && addSlug()} aria-label="Thêm đề" />
      <datalist id="cprobs">{options.slice(0, 400).map((p: any) => <option key={p.slug} value={p.slug}>{p.title}</option>)}</datalist>
      <button className="btn" onClick={addSlug} disabled={!add.trim()}>Thêm đề</button>
      {!isNew && <button className="btn ghost" style={{ marginLeft: "auto" }} onClick={del}>Xoá cuộc thi</button>}
    </div>
  </>);
}
