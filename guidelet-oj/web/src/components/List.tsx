import { ReactNode, useEffect, useMemo, useState } from "react";

/** Thanh phân trang dùng chung cho mọi bảng. */
export function Pager({ page, pages, onPage, size, onSize, sizes = [10, 25, 50, 100] }: {
  page: number; pages: number; onPage: (p: number) => void; size: number; onSize: (n: number) => void; sizes?: number[] }) {
  const nums: (number | "…")[] = [];
  for (let i = 1; i <= pages; i++) {
    if (i === 1 || i === pages || Math.abs(i - page) <= 1) nums.push(i);
    else if (nums[nums.length - 1] !== "…") nums.push("…");
  }
  return <nav className="pager" aria-label="Phân trang">
    <button className="pg" disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Trang trước">‹</button>
    {nums.map((n, i) => n === "…" ? <span key={"e" + i} className="pgdots">…</span> :
      <button key={n} className={"pg " + (n === page ? "on" : "")} aria-current={n === page ? "page" : undefined} onClick={() => onPage(n)}>{n}</button>)}
    <button className="pg" disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Trang sau">›</button>
    <label className="small muted pgsize">Mỗi trang <select value={size} onChange={e => onSize(+e.target.value)}>{sizes.map(n => <option key={n}>{n}</option>)}</select></label>
  </nav>;
}

const norm = (s: string) => s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/đ/g, "d");

/** Lọc theo ô tìm kiếm + phân trang phía client cho một danh sách. `text` trả chuỗi để tìm trong mỗi dòng. */
export function useList<T>(rows: T[] | null | undefined, text: (r: T) => string, opts: { size?: number; key?: string } = {}) {
  const [q, setQ] = useState("");
  const [size, setSize] = useState<number>(() => {
    try { return +(localStorage.getItem("oj.size." + (opts.key || "x")) || opts.size || 25); } catch { return opts.size || 25; }
  });
  const [page, setPage] = useState(1);
  useEffect(() => { try { localStorage.setItem("oj.size." + (opts.key || "x"), String(size)); } catch {} }, [size]);
  useEffect(() => setPage(1), [q, size]);
  const filtered = useMemo(() => {
    const all = rows || []; if (!q.trim()) return all;
    const words = norm(q).split(/\s+/).filter(Boolean);
    return all.filter(r => { const t = norm(text(r)); return words.every(w => t.includes(w)); });
  }, [rows, q]);
  const pages = Math.max(1, Math.ceil(filtered.length / size));
  const cur = Math.min(page, pages);
  const shown = filtered.slice((cur - 1) * size, cur * size);
  return { q, setQ, shown, total: filtered.length, all: (rows || []).length, page: cur, pages, setPage, size, setSize };
}

type L = ReturnType<typeof useList<any>>;

/** Ô tìm kiếm + đếm số dòng, đặt ngay trên bảng (không đổi bố cục trang). */
export function ListSearch({ l, placeholder = "Tìm…", children }: { l: L; placeholder?: string; children?: ReactNode }) {
  return <div className="listbar">
    <input className="search" placeholder={placeholder} value={l.q} onChange={e => l.setQ(e.target.value)} aria-label={placeholder} />
    {children}
    <span className="muted small listcount">{l.total === l.all ? `${l.all} mục` : `${l.total} / ${l.all} mục`}</span>
  </div>;
}

/** Phân trang đặt dưới bảng; tự ẩn khi chỉ có một trang nhỏ. */
export function ListPager({ l }: { l: L }) {
  if (l.total <= 10 && l.pages <= 1) return null;
  return <Pager page={l.page} pages={l.pages} onPage={l.setPage} size={l.size} onSize={l.setSize} />;
}
