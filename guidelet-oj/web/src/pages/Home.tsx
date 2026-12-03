import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, sse, ago } from "../api";
import { Md } from "../md";
import { useApp } from "../App";
import { Mark } from "../components/Brand";

type Tool = { name: string; status?: string; summary?: string };
type Msg = { role: "user" | "assistant"; content: string; tools?: Tool[] };
type Chat = { id: string; title: string; updated_at: number };
type Draft = { kind?: string; title: string; legend: string; input: string; output: string; note?: string; time_limit_ms?: number;
  memory_limit_mb?: number; samples: { input: string; output: string }[]; tags?: string[]; estimated_rating?: number; missing?: string[] };
const TOOL_VI: Record<string, string> = { search_knowledge: "Tra bài giảng", search_problems: "Tìm trong kho đề", get_problem: "Đọc đề", get_user_progress: "Xem tiến độ của bạn",
  run_code: "Chạy code", draft_problem: "Soạn đề nháp" };
const SUGGEST: [string, string, boolean][] = [
  ["Giải thích quy hoạch động", "Giải thích quy hoạch động cho người mới, kèm một ví dụ nhỏ.", true],
  ["Tìm bài hai con trỏ ~1200", "Gợi ý 3 bài hai con trỏ khoảng 1100–1300 để luyện.", true],
  ["Mình nên học gì tiếp?", "Dựa trên những bài mình đã giải, mình nên học gì tiếp?", true],
  ["Tạo đề từ ý tưởng", "Mình muốn tạo một đề: ", false],
  ["Dán đề để luyện", "Tạo giúp mình đề này để luyện:\n", false],
];

export default function Home() {
  const { me } = useApp(); const { id } = useParams(); const nav = useNavigate();
  const [chats, setChats] = useState<Chat[]>([]); const [msgs, setMsgs] = useState<Msg[]>([]);
  const [live, setLive] = useState<Tool[]>([]); const [busy, setBusy] = useState(false); const [text, setText] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null); const [dup, setDup] = useState<any>(null);
  const [side, setSide] = useState(false);
  const ta = useRef<HTMLTextAreaElement>(null); const end = useRef<HTMLDivElement>(null); const skipLoad = useRef<string | null>(null);
  const loadChats = () => me && api<Chat[]>("/api/chats").then(setChats).catch(() => {});
  useEffect(() => { loadChats(); }, [me]);
  useEffect(() => { const q = new URLSearchParams(location.search).get("q"); if (q) setText(q); }, []);
  useEffect(() => {
    if (!id) { setMsgs([]); setDraft(null); setDup(null); return; }
    if (skipLoad.current === id) { skipLoad.current = null; return; }
    api(`/api/chats/${id}`).then(c => { setMsgs(c.messages); setDraft(c.draft); setDup(c.duplicate); }).catch(() => nav("/"));
  }, [id]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end", behavior: "smooth" }); }, [msgs, live, draft]);
  useEffect(() => { const t = ta.current; if (t) { t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 240) + "px"; } }, [text]);

  const send = async (m: string) => {
    if (!m.trim() || busy || !me) return;
    setMsgs(x => [...x, { role: "user", content: m }]); setText(""); setBusy(true); setLive([]);
    const tools: Tool[] = [];
    await sse(`/api/chats/${id || "new"}/messages`, { message: m }, (ev, d) => {
      if (ev === "thread" && !id) { skipLoad.current = d.id; nav(`/chat/${d.id}`, { replace: true }); }
      else if (ev === "tool") {
        if (d.status === "started") tools.push({ name: d.name, status: "running" });
        else { const t = [...tools].reverse().find(x => x.name === d.name && x.status === "running"); if (t) { t.status = "done"; t.summary = d.summary; } }
        setLive([...tools]);
      } else if (ev === "message") setMsgs(x => [...x, { role: "assistant", content: d.content, tools: [...tools] }]);
      else if (ev === "draft") { setDraft(d.draft); setDup(d.duplicate); }
      else if (ev === "error") setMsgs(x => [...x, { role: "assistant", content: "⚠️ " + d.message }]);
    });
    setBusy(false); setLive([]); loadChats(); ta.current?.focus();
  };
  const del = async (c: Chat) => { await api(`/api/chats/${c.id}`, { method: "DELETE" }); if (c.id === id) nav("/"); loadChats(); };
  const prefill = (q: string) => { setText(q); setTimeout(() => { ta.current?.focus(); ta.current?.setSelectionRange(q.length, q.length); }, 0); };

  const composer = (
    <form className="hcompose" onSubmit={e => { e.preventDefault(); send(text); }}>
      <div className="hbox">
        <textarea ref={ta} rows={1} value={text} disabled={!me} onChange={e => setText(e.target.value)} aria-label="Tin nhắn cho Guidelet AI"
          placeholder={me ? "Hỏi Guidelet AI về thuật toán, dán code, kể ý tưởng ra đề…" : "Đăng nhập để trò chuyện với Guidelet AI"}
          onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }} />
        <button className="hsend" disabled={!me || busy || !text.trim()} aria-label="Gửi">↑</button>
      </div>
    </form>);
  const empty = !msgs.length;
  return (
    <div className="home">
      <aside className={"hside " + (side ? "open" : "")}>
        <button className="btn primary" style={{ width: "100%" }} onClick={() => { nav("/"); setSide(false); }}>＋ Cuộc trò chuyện mới</button>
        <div className="ck" style={{ margin: "14px 4px 6px" }}>Gần đây</div>
        {!me ? <p className="small muted" style={{ padding: "0 4px" }}>Đăng nhập để lưu hội thoại.</p> : !chats.length ? <p className="small muted" style={{ padding: "0 4px" }}>Chưa có cuộc trò chuyện.</p> :
          chats.map(c => <div key={c.id} className={"hitem " + (c.id === id ? "on" : "")}>
            <Link to={`/chat/${c.id}`} onClick={() => setSide(false)}>{c.title}<span className="small muted">{ago(c.updated_at)}</span></Link>
            <button className="x" title="Xoá" aria-label={`Xoá ${c.title}`} onClick={() => del(c)}>✕</button></div>)}
        <div className="hlinks"><Link to="/de-cua-toi">Đề của tôi →</Link><Link to="/bai-tap">Kho bài tập →</Link><Link to="/lo-trinh">Lộ trình →</Link></div>
      </aside>
      <section className="hmain">
        <button className="btn ghost small hside-toggle" onClick={() => setSide(!side)}>☰ Trò chuyện</button>
        {empty ? <div className="hscroll center"><div className="hero">
            <Mark size={60} />
            <h1>{me ? `Chào ${me.display_name}, hôm nay luyện gì?` : "Guidelet AI"}</h1>
            <p className="muted">Hỏi về thuật toán, tìm bài vừa sức, chạy thử code, hoặc kể ý tưởng để biến thành một đề có bộ test.</p>
            {composer}
            {me ? <div className="chips2">{SUGGEST.map(([l, q, direct]) => <button key={l} onClick={() => direct ? send(q) : prefill(q)}>{l}</button>)}</div>
              : <Link className="btn primary" to="/dang-nhap">Đăng nhập để bắt đầu</Link>}
          </div></div> : <>
          <div className="hscroll"><div className="thread">
            {msgs.map((m, i) => m.role === "user" ? <div key={i} className="hu">{m.content}</div> :
              <div key={i} className="ha"><div className="ha-av"><Mark size={26} /></div><div className="ha-body">
                {!!m.tools?.length && <div className="tchips">{m.tools.map((t, j) => <span key={j}>✓ {TOOL_VI[t.name] || t.name}{t.summary ? ` · ${t.summary}` : ""}</span>)}</div>}
                <Md text={m.content} /></div></div>)}
            {busy && <div className="ha"><div className="ha-av"><Mark size={26} /></div><div className="ha-body"><div className="tchips">
              {live.length ? live.map((t, j) => <span key={j} className={t.status === "done" ? "" : "run"}>{t.status === "done" ? "✓" : "◌"} {TOOL_VI[t.name] || t.name}{t.summary ? ` · ${t.summary}` : "…"}</span>) : <span className="run">◌ Đang suy nghĩ…</span>}</div></div></div>}
            {draft && !busy && id && <DraftCard tid={id} d={draft} dup={dup} onEdit={() => prefill("Sửa đề: ")} />}
            <div ref={end} /></div></div>
          {composer}
          <div className="small muted hnote">Guidelet AI có thể sai. Mọi khẳng định về code đều được chạy trên máy chấm. Enter để gửi, Shift+Enter để xuống dòng.</div></>}
      </section>
    </div>
  );
}

function DraftCard({ tid, d, dup, onEdit }: { tid: string; d: Draft; dup: any; onEdit: () => void }) {
  const nav = useNavigate(); const [busy, setBusy] = useState(false); const [err, setErr] = useState(""); const [note, setNote] = useState(""); const [open, setOpen] = useState(false);
  const create = async () => {
    setBusy(true); setErr("");
    try { const r = await api(`/api/chats/${tid}/create`, { method: "POST", json: { source_note: note } }); nav(`/bai/${r.slug}`); }
    catch (e: any) { setErr(e.message); setBusy(false); }
  };
  return (
    <div className="dcard">
      <div className="dhead"><span className="ck">Đề nháp · {d.kind === "paste" ? "từ đề dán vào" : "từ ý tưởng"}</span>
        <span className="small muted">⏱ {(d.time_limit_ms || 1000) / 1000} giây · ▦ {d.memory_limit_mb || 256} MB{d.estimated_rating ? ` · ~${d.estimated_rating}` : ""}</span></div>
      <h3>{d.title}</h3>
      <div className={"dbody " + (open ? "open" : "")}>
        <Md text={d.legend} /><div className="sh">Dữ liệu vào</div><Md text={d.input} /><div className="sh">Kết quả</div><Md text={d.output} />
        {d.samples.map((s, i) => <div className="samples" key={i}><div><div className="slab">Ví dụ {i + 1} · vào</div><pre>{s.input}</pre></div><div><div className="slab">ra</div><pre>{s.output}</pre></div></div>)}
        {d.note && <><div className="sh">Ghi chú</div><Md text={d.note} /></>}
      </div>
      <button className="lnk" onClick={() => setOpen(!open)}>{open ? "Thu gọn" : "Xem toàn bộ đề"}</button>
      {!!d.missing?.length && <div className="banner" style={{ marginTop: 10 }}>Còn thiếu: {d.missing.join(", ")}. Trả lời trong khung chat để bổ sung.</div>}
      {dup && <div className="banner" style={{ marginTop: 10 }}>Đề này gần giống <Link to={`/bai/${dup.slug}`}>{dup.slug} · {dup.title}</Link> trong kho (độ giống {dup.similarity}). Bạn có thể luyện đề có sẵn thay vì tạo mới.</div>}
      {d.kind === "paste" && <div className="field" style={{ marginTop: 10 }}><label htmlFor="srcnote">Nguồn đề (không bắt buộc)</label><input id="srcnote" value={note} onChange={e => setNote(e.target.value)} placeholder="URL hoặc tên kỳ thi" /></div>}
      {err && <p className="err">{err}</p>}
      <div className="dact"><button className="btn primary" disabled={busy || !!d.missing?.length} onClick={create}>{busy ? "Đang tạo…" : "Tạo đề này"}</button>
        <button className="btn" onClick={onEdit}>Sửa</button>
        <span className="small muted">Đề riêng tư, nhãn “nguồn: người dùng cung cấp”. Sau khi tạo, hệ thống sinh bộ test và lời giải tham chiếu (3–8 phút).</span></div>
    </div>);
}
