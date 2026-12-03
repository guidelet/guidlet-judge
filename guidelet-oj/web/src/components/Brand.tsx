// Bộ nhận diện Guidelet: chữ g là một đường đi từ đỉnh xuất phát (vòng tròn) tới đích (chấm cam).
export function Mark({ size = 28, title }: { size?: number; title?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" role={title ? "img" : undefined} aria-label={title} aria-hidden={title ? undefined : true}>
      <rect width="64" height="64" rx="15" fill="var(--brand)" />
      <g fill="none" stroke="#fff" strokeWidth="5.5" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="28.5" cy="27" r="10.5" /><path d="M39 17 V40 a11 11 0 0 1 -11 11 h-4" />
      </g>
      <circle cx="39" cy="15.5" r="4.6" fill="#fff" /><circle cx="39" cy="15.5" r="2" fill="var(--brand)" />
      <circle cx="21" cy="51" r="4.6" fill="var(--goal)" />
    </svg>
  );
}

export function Logo() {
  return <span className="logo"><Mark size={28} /><span className="wm">guidelet</span><span className="oj">OJ</span></span>;
}

// Minh hoạ trạng thái trống: một đồ thị nhỏ, đường đi tô màu dẫn tới đích.
const N: [number, number][] = [[20, 60], [62, 28], [108, 46], [92, 92], [140, 100], [178, 64], [214, 92]];
const E: [number, number][] = [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [1, 3], [2, 5]];
const P = [0, 1, 2, 5, 6];
export function PathArt({ width = 236, dim = false }: { width?: number; dim?: boolean }) {
  return (
    <svg width={width} viewBox="0 0 236 124" aria-hidden="true" className="pathart" style={{ opacity: dim ? .7 : 1 }}>
      {E.map(([a, b], i) => <line key={i} x1={N[a][0]} y1={N[a][1]} x2={N[b][0]} y2={N[b][1]} stroke="var(--line)" strokeWidth="3" strokeLinecap="round" />)}
      {P.slice(0, -1).map((a, i) => <line key={"p" + i} x1={N[a][0]} y1={N[a][1]} x2={N[P[i + 1]][0]} y2={N[P[i + 1]][1]} stroke="var(--brand)" strokeWidth="5" strokeLinecap="round" strokeDasharray={i === P.length - 2 ? "2 9" : undefined} />)}
      {N.map(([x, y], i) => i === 0 ? <g key={i}><circle cx={x} cy={y} r="10" fill="var(--brand)" /><circle cx={x} cy={y} r="4" fill="var(--surface)" /></g>
        : i === 6 ? <circle key={i} cx={x} cy={y} r="11" fill="var(--goal)" />
        : <circle key={i} cx={x} cy={y} r="7" fill="var(--surface)" stroke={P.includes(i) ? "var(--brand)" : "var(--line)"} strokeWidth="3.5" />)}
    </svg>
  );
}

export function Empty({ title, children }: { title: string; children?: React.ReactNode }) {
  return <div className="emptyart"><PathArt /><b>{title}</b>{children && <div className="muted">{children}</div>}</div>;
}

export function Loading({ label = "Đang tải…" }: { label?: string }) {
  return <div className="loading" role="status" aria-label={label}><Mark size={40} /></div>;
}
