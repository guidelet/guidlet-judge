/** Ảnh đại diện: ảnh đã tải lên (/api/media) hoặc chữ viết tắt của tên. */
export default function Avatar({ name, src, size = 30, className = "" }: { name: string; src?: string | null; size?: number; className?: string }) {
  const ok = !!src && /^\/api\/media\/[0-9a-f]{24}\.webp$/.test(src);
  const style = { width: size, height: size, fontSize: Math.max(10, Math.round(size * 0.36)) };
  return ok ? <img className={"av " + className} src={src!} alt="" width={size} height={size} style={style} loading="lazy" referrerPolicy="no-referrer" />
    : <span className={"av av-txt " + className} style={style} aria-hidden="true">{(name || "?").trim().slice(0, 2).toUpperCase()}</span>;
}
