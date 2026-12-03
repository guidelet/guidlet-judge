import { CSSProperties, PointerEvent, ReactNode, useEffect, useRef, useState } from "react";

export type PanelId = "stmt" | "chat" | "code" | "tests";

type Layout = { left: number; right: number; results: number | null; resultPixels: number; drawerOpen: boolean; preset: "default" | "focus" | "" };
const KEY = "oj.layout.v2";
const wideDrawer = () => window.matchMedia("(min-width: 1500px)").matches;
const defaultLayout = (): Layout => ({ left: 318, right: 344, results: null, resultPixels: 236, drawerOpen: wideDrawer(), preset: "default" });
const FOCUS: Layout = { left: 260, right: 344, results: null, resultPixels: 180, drawerOpen: false, preset: "focus" };
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));

function initialLayout(): Layout {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || "null");
    if (saved) return {
      left: typeof saved.left === "number" ? clamp(saved.left, 200, 460) : 318,
      right: typeof saved.right === "number" ? clamp(saved.right, 270, 520) : 344,
      results: typeof saved.results === "number" ? clamp(saved.results, 15, 85) : null,
      resultPixels: saved.resultPixels === 180 ? 180 : 236,
      drawerOpen: typeof saved.drawerOpen === "boolean" ? saved.drawerOpen : wideDrawer(),
      preset: saved.preset === "focus" || saved.preset === "default" ? saved.preset : "",
    };
  } catch {}
  return defaultLayout();
}

export default function Layout4({ panels, renderChat, feedbackSubmissionId, question, openRequest }: {
  panels: Record<Exclude<PanelId, "chat">, ReactNode>;
  renderChat: (closeControl: ReactNode, open: boolean) => ReactNode;
  feedbackSubmissionId?: string;
  openRequest: number;
  question: string | null;
}) {
  const [layout, setLayout] = useState(initialLayout);
  const workspace = useRef<HTMLDivElement>(null);
  const center = useRef<HTMLDivElement>(null);

  const openButton = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const openedFor = useRef(new Set<string>());
  const focusAfterToggle = useRef(false);

  useEffect(() => {
    try { localStorage.setItem(KEY, JSON.stringify(layout)); } catch {}
    if (focusAfterToggle.current) {
      focusAfterToggle.current = false;
      (layout.drawerOpen ? closeButton.current : openButton.current)?.focus();
    }
  }, [layout]);

  useEffect(() => {
    if (!feedbackSubmissionId || openedFor.current.has(feedbackSubmissionId)) return;
    openedFor.current.add(feedbackSubmissionId);
    setLayout(previous => previous.drawerOpen ? previous : { ...previous, drawerOpen: true, preset: "" });
  }, [feedbackSubmissionId]);

  useEffect(() => {
    if (question) setLayout(previous => previous.drawerOpen ? previous : { ...previous, drawerOpen: true, preset: "" });
  }, [question]);

  useEffect(() => {
    if (openRequest) setLayout(previous => previous.drawerOpen ? previous : { ...previous, drawerOpen: true, preset: "" });
  }, [openRequest]);

  const toggleDrawer = (drawerOpen: boolean) => {
    focusAfterToggle.current = true;
    setLayout(previous => ({ ...previous, drawerOpen, preset: "" }));
  };

  const resize = (key: "left" | "right" | "results", value: number) => {
    const [min, max] = key === "results" ? [15, 85] : key === "left" ? [200, 460] : [270, 520];
    setLayout(previous => ({ ...previous, [key]: clamp(Math.round(value), min, max), preset: "" }));
  };

  const startResize = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const separator = (key: "left" | "right" | "results", label: string) => {
    const horizontal = key === "results";
    const defaultHeight = layout.resultPixels;
    return <div className={horizontal ? "split h" : "split v"} role="separator" tabIndex={0}
      aria-label={label} aria-orientation={horizontal ? "horizontal" : "vertical"}
      aria-valuemin={horizontal ? 15 : key === "left" ? 200 : 270}
      aria-valuemax={horizontal ? 85 : key === "left" ? 460 : 520}
      aria-valuenow={layout[key] ?? 32}
      onPointerDown={startResize}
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

  const panel = (id: Exclude<PanelId, "chat">, name: string) => <section className={`pn workspace-${id}`} aria-label={name}>{panels[id]}</section>;

  return <>
    <div className="lbar">
      <span className="muted small">Bố cục:</span>
      <button className={`lp ${layout.preset === "default" ? "on" : ""}`} onClick={() => setLayout(defaultLayout())}>Mặc định</button>
      <button className={`lp ${layout.preset === "focus" ? "on" : ""}`} onClick={() => setLayout(FOCUS)}>Tập trung code</button>
      <button className="lp" onClick={() => setLayout(defaultLayout())}>↺ Đặt lại</button>
    </div>
    <div ref={workspace} className={`workspace-m ${layout.drawerOpen ? "" : "workspace-collapsed"}`} style={{
      "--workspace-left": `${layout.left}px`,
      "--workspace-right": `${layout.right}px`,
      "--workspace-results": layout.results === null
        ? `clamp(15%, ${layout.resultPixels}px, 85%)` : `${layout.results}%`,
    } as CSSProperties}>
      {panel("stmt", "Đề bài")}
      {separator("left", "Đổi chiều rộng Đề bài")}
      <div ref={center} className="workspace-center">
        {panel("code", "Code")}
        {separator("results", "Đổi chiều cao Code và Kết quả")}
        {panel("tests", "Kiểm thử")}
      </div>
      {layout.drawerOpen && separator("right", "Đổi chiều rộng Trợ lý")}
      {!layout.drawerOpen && <button ref={openButton} type="button" className="workspace-drawer-rail"
        aria-label="Mở Trợ lý" aria-expanded={false} aria-controls="workspace-assistant" onClick={() => toggleDrawer(true)}>
        <span aria-hidden="true">✦</span><span aria-hidden="true" className="workspace-drawer-label">Trợ lý</span>
      </button>}
      <div id="workspace-assistant" className="workspace-drawer" hidden={!layout.drawerOpen}>
        <section className="pn workspace-chat" aria-label="Trợ lý">
          {renderChat(<button ref={closeButton} type="button" className="workspace-drawer-close"
            aria-label="Đóng Trợ lý" aria-expanded={true} aria-controls="workspace-assistant" onClick={() => toggleDrawer(false)}>×</button>, layout.drawerOpen)}
        </section>
      </div>
    </div>
  </>;
}
