// Bố cục 4 khung: kéo ⠿ để đổi chỗ, kéo vạch chia để đổi kích thước, bấm đúp tiêu đề để phóng to.
import { ReactNode, useEffect, useRef, useState } from "react";
import { api } from "../api";

export type PanelId = "stmt" | "chat" | "code" | "tests";
export type L = { c1: number; r0: number; r1: number; order: PanelId[] };
export const DEF: L = { c1: 44, r0: 58, r1: 66, order: ["stmt", "chat", "code", "tests"] };
export const PRESETS: Record<string, [string, L]> = {
  default: ["Mặc định", DEF],
  focus: ["Tập trung code", { c1: 34, r0: 72, r1: 76, order: ["stmt", "chat", "code", "tests"] }],
  chat: ["Trợ lý rộng", { c1: 40, r0: 45, r1: 60, order: ["stmt", "code", "chat", "tests"] }],
};
const NAMES: Record<PanelId, string> = { stmt: "Đề bài", chat: "Trợ lý", code: "Code", tests: "Kiểm thử" };

export function Grip({ id, onDrag }: { id: PanelId; onDrag: (id: PanelId, e: React.PointerEvent) => void }) {
  return <button className="grip" title="Kéo để đổi chỗ khung" aria-label={`Kéo khung ${NAMES[id]}`} onPointerDown={e => onDrag(id, e)}>⠿</button>;
}

export default function Layout4({ panels, loggedIn }: { panels: (grip: (id: PanelId) => ReactNode) => Record<PanelId, ReactNode>; loggedIn: boolean }) {
  const [l, setL] = useState<L>(() => { try { return JSON.parse(localStorage.getItem("oj.layout") || "") as L; } catch { return DEF; } });
  const [preset, setPreset] = useState<string>("");
  const [max, setMax] = useState<PanelId | null>(null);
  const [drag, setDrag] = useState<{ id: PanelId; tgt: number | null } | null>(null);
  const ws = useRef<HTMLDivElement>(null); const ghost = useRef<HTMLDivElement>(null);
  const saveT = useRef<number>();
  useEffect(() => { if (loggedIn) api<L | null>("/api/layout/solve").then(x => x && x.order?.length === 4 && setL(x)).catch(() => {}); }, [loggedIn]);
  const persist = (n: L) => {
    try { localStorage.setItem("oj.layout", JSON.stringify(n)); } catch {}
    if (loggedIn) { clearTimeout(saveT.current); saveT.current = window.setTimeout(() => api("/api/layout/solve", { method: "PUT", json: n }).catch(() => {}), 600); }
  };
  const update = (n: L, p = "") => { setL(n); setPreset(p); persist(n); };

  const startResize = (key: "c1" | "r0" | "r1", e: React.PointerEvent) => {
    e.preventDefault(); const el = e.currentTarget as HTMLElement; el.setPointerCapture(e.pointerId); el.classList.add("act");
    const box = (key === "c1" ? ws.current! : el.parentElement!).getBoundingClientRect();
    let cur = l;
    const mv = (ev: PointerEvent) => {
      let f = key === "c1" ? (ev.clientX - box.left) / box.width : (ev.clientY - box.top) / box.height;
      f = Math.min(.85, Math.max(.15, f)); cur = { ...cur, [key]: Math.round(f * 1000) / 10 }; setL(cur);
    };
    const up = () => { el.classList.remove("act"); el.removeEventListener("pointermove", mv); el.removeEventListener("pointerup", up); setPreset(""); persist(cur); };
    el.addEventListener("pointermove", mv); el.addEventListener("pointerup", up);
  };
  const onKeyResize = (key: "c1" | "r0" | "r1", e: React.KeyboardEvent) => {
    const d = (e.key === "ArrowRight" || e.key === "ArrowDown") ? 2 : (e.key === "ArrowLeft" || e.key === "ArrowUp") ? -2 : 0;
    if (d) { e.preventDefault(); update({ ...l, [key]: Math.min(85, Math.max(15, l[key] + d)) }); }
  };
  const startDrag = (id: PanelId, e: React.PointerEvent) => {
    e.preventDefault(); const g = e.currentTarget as HTMLElement; g.setPointerCapture(e.pointerId);
    const from = l.order.indexOf(id); let tgt: number | null = null;
    setDrag({ id, tgt: null });
    const mv = (ev: PointerEvent) => {
      if (ghost.current) { ghost.current.style.left = ev.clientX + 12 + "px"; ghost.current.style.top = ev.clientY + 12 + "px"; }
      const s = (document.elementFromPoint(ev.clientX, ev.clientY) as HTMLElement | null)?.closest("[data-slot]") as HTMLElement | null;
      const n = s ? +s.dataset.slot! : null; tgt = n !== null && n !== from ? n : null; setDrag({ id, tgt });
    };
    const up = () => {
      g.removeEventListener("pointermove", mv); g.removeEventListener("pointerup", up); setDrag(null);
      if (tgt !== null) { const o = [...l.order]; [o[from], o[tgt]] = [o[tgt], o[from]]; update({ ...l, order: o }); }
    };
    g.addEventListener("pointermove", mv); g.addEventListener("pointerup", up);
  };
  const content = panels(id => <Grip id={id} onDrag={startDrag} />);
  const slot = (i: number) => {
    const id = l.order[i];
    return <div className={"slot " + (drag?.tgt === i ? "tgt " : "") + (max === id ? "big" : "")} data-slot={i}
      onDoubleClick={e => { if ((e.target as HTMLElement).closest(".ph") && !(e.target as HTMLElement).closest("button,select,input")) setMax(max === id ? null : id); }}>
      <section className={"pn " + (drag?.id === id ? "drag" : "")} aria-label={NAMES[id]}>{content[id]}</section></div>;
  };
  return (
    <>
      <div className="lbar">
        <span className="muted small">Bố cục:</span>
        {Object.entries(PRESETS).map(([k, [name, v]]) => <button key={k} className={"lp " + (preset === k ? "on" : "")} onClick={() => { setMax(null); update(v, k); }}>{name}</button>)}
        <button className="lp" onClick={() => { setMax(null); update(DEF, "default"); }}>↺ Đặt lại</button>
        <span className="muted small" style={{ marginLeft: "auto" }}>Kéo ⠿ để đổi chỗ · bấm đúp tiêu đề để phóng to</span>
      </div>
      <div ref={ws} className={"ws4 " + (max ? "max" : "")} style={{ ["--c1" as any]: l.c1 + "%", ["--r0" as any]: l.r0 + "%", ["--r1" as any]: l.r1 + "%" }}>
        <div className="col c0">{slot(0)}<div className="split h" role="separator" tabIndex={0} aria-label="Đổi chiều cao" onPointerDown={e => startResize("r0", e)} onKeyDown={e => onKeyResize("r0", e)} />{slot(1)}</div>
        <div className="split v" role="separator" tabIndex={0} aria-label="Đổi chiều rộng" onPointerDown={e => startResize("c1", e)} onKeyDown={e => onKeyResize("c1", e)} />
        <div className="col c1">{slot(2)}<div className="split h" role="separator" tabIndex={0} aria-label="Đổi chiều cao" onPointerDown={e => startResize("r1", e)} onKeyDown={e => onKeyResize("r1", e)} />{slot(3)}</div>
      </div>
      {drag && <div ref={ghost} className="dragghost">⠿ {NAMES[drag.id]}</div>}
    </>
  );
}
