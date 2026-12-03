import { CSSProperties, PointerEvent, ReactNode, useRef, useState } from "react";

export type PanelId = "stmt" | "chat" | "code" | "tests";

type Layout = { left: number; right: number; results: number | null; preset: "default" | "focus" | "" };
const KEY = "oj.layout.v2";
const DEFAULT: Layout = { left: 318, right: 344, results: null, preset: "default" };
const FOCUS: Layout = { left: 260, right: 344, results: null, preset: "focus" };
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));

function initialLayout(): Layout {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || "null");
    if (saved) return {
      left: typeof saved.left === "number" ? clamp(saved.left, 200, 460) : DEFAULT.left,
      right: typeof saved.right === "number" ? clamp(saved.right, 270, 520) : DEFAULT.right,
      results: typeof saved.results === "number" ? clamp(saved.results, 15, 85) : null,
      preset: saved.preset === "focus" || saved.preset === "default" ? saved.preset : "",
    };
  } catch {}
  return DEFAULT;
}

export default function Layout4({ panels }: { panels: Record<PanelId, ReactNode> }) {
  const [layout, setLayout] = useState(initialLayout);
  const workspace = useRef<HTMLDivElement>(null);
  const center = useRef<HTMLDivElement>(null);

  const update = (next: Layout) => {
    setLayout(next);
    try { localStorage.setItem(KEY, JSON.stringify(next)); } catch {}
  };

  const resize = (key: "left" | "right" | "results", value: number) => {
    const [min, max] = key === "results" ? [15, 85] : key === "left" ? [200, 460] : [270, 520];
    update({ ...layout, [key]: clamp(Math.round(value), min, max), preset: "" });
  };

  const startResize = (key: "left" | "right" | "results", event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const separator = (key: "left" | "right" | "results", label: string) => {
    const horizontal = key === "results";
    const defaultHeight = layout.preset === "focus" ? 180 : 236;
    return <div className={horizontal ? "split h" : "split v"} role="separator" tabIndex={0}
      aria-label={label} aria-orientation={horizontal ? "horizontal" : "vertical"}
      aria-valuemin={horizontal ? 15 : key === "left" ? 200 : 270}
      aria-valuemax={horizontal ? 85 : key === "left" ? 460 : 520}
      aria-valuenow={layout[key] ?? 32}
      onPointerDown={event => startResize(key, event)}
      onPointerMove={event => {
        if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
        const box = (horizontal ? center.current : workspace.current)?.getBoundingClientRect();
        if (!box) return;
        resize(key, horizontal ? (box.bottom - event.clientY) / box.height * 100
          : key === "left" ? event.clientX - box.left : box.right - event.clientX);
      }}
      onKeyDown={event => {
        const keys = horizontal ? ["ArrowUp", "ArrowDown"] : ["ArrowRight", "ArrowLeft"];
        const direction = keys.indexOf(event.key);
        if (direction < 0) return;
        event.preventDefault();
        const value = layout[key] ?? clamp(defaultHeight / (center.current?.clientHeight || 1) * 100, 15, 85);
        resize(key, value + (direction === 0 ? 1 : -1) * (key === "right" ? -1 : 1) * (horizontal ? 2 : 12));
      }} />;
  };

  const panel = (id: PanelId, name: string) => <section className={`pn workspace-${id}`} aria-label={name}>{panels[id]}</section>;

  return <>
    <div className="lbar">
      <span className="muted small">Bố cục:</span>
      <button className={`lp ${layout.preset === "default" ? "on" : ""}`} onClick={() => update(DEFAULT)}>Mặc định</button>
      <button className={`lp ${layout.preset === "focus" ? "on" : ""}`} onClick={() => update(FOCUS)}>Tập trung code</button>
      <button className="lp" onClick={() => update(DEFAULT)}>↺ Đặt lại</button>
    </div>
    <div ref={workspace} className="workspace-m" style={{
      "--workspace-left": `${layout.left}px`,
      "--workspace-right": `${layout.right}px`,
      "--workspace-results": layout.results === null
        ? `clamp(15%, ${layout.preset === "focus" ? 180 : 236}px, 85%)` : `${layout.results}%`,
    } as CSSProperties}>
      {panel("stmt", "Đề bài")}
      {separator("left", "Đổi chiều rộng Đề bài")}
      <div ref={center} className="workspace-center">
        {panel("code", "Code")}
        {separator("results", "Đổi chiều cao Code và Kết quả")}
        {panel("tests", "Kiểm thử")}
      </div>
      {separator("right", "Đổi chiều rộng Trợ lý")}
      {panel("chat", "Trợ lý")}
    </div>
  </>;
}
