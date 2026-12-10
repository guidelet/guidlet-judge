import { useEffect, useState } from "react";

export type ThemePref = "system" | "light" | "dark";
const KEY = "oj.theme";

function read(): ThemePref {
  try { const v = localStorage.getItem(KEY); return v === "light" || v === "dark" ? v : "system"; } catch { return "system"; }
}
const sysDark = () => !!window.matchMedia?.("(prefers-color-scheme: dark)").matches;

export function applyTheme(p: ThemePref = read()) {
  const r = document.documentElement;
  if (p === "system") r.removeAttribute("data-theme"); else r.setAttribute("data-theme", p);
  window.dispatchEvent(new Event("oj-theme"));
}

export function isDark() {
  const p = read(); return p === "dark" || (p === "system" && sysDark());
}

/** true khi giao diện đang tối (dùng cho Monaco: vs-dark / light). */
export function useDark() {
  const [d, setD] = useState(isDark());
  useEffect(() => {
    const f = () => setD(isDark());
    const mq = window.matchMedia?.("(prefers-color-scheme: dark)");
    window.addEventListener("oj-theme", f); mq?.addEventListener?.("change", f);
    return () => { window.removeEventListener("oj-theme", f); mq?.removeEventListener?.("change", f); };
  }, []);
  return d;
}

const LABEL: Record<ThemePref, string> = { system: "Theo hệ thống", light: "Sáng", dark: "Tối" };
const NEXT: Record<ThemePref, ThemePref> = { system: "light", light: "dark", dark: "system" };

export function ThemeToggle() {
  const [p, setP] = useState<ThemePref>(read());
  const set = (v: ThemePref) => { try { v === "system" ? localStorage.removeItem(KEY) : localStorage.setItem(KEY, v); } catch {} setP(v); applyTheme(v); };
  const icon = p === "light" ? <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><circle cx="12" cy="12" r="4.5" fill="currentColor" /><g stroke="currentColor" strokeWidth="2" strokeLinecap="round">{[0, 45, 90, 135, 180, 225, 270, 315].map(a => <line key={a} x1="12" y1="2.5" x2="12" y2="4.5" transform={`rotate(${a} 12 12)`} />)}</g></svg>
    : p === "dark" ? <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" fill="currentColor" /></svg>
    : <svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><circle cx="12" cy="12" r="8" fill="none" stroke="currentColor" strokeWidth="2" /><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor" /></svg>;
  return <button className="btn ghost small themebtn" onClick={() => set(NEXT[p])} title={`Giao diện: ${LABEL[p]} (bấm để đổi)`} aria-label={`Giao diện: ${LABEL[p]}`}>{icon}</button>;
}
