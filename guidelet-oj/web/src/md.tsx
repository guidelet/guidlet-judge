import { useEffect, useRef, useState } from "react";
import { marked } from "marked";
import katex from "katex";
import { useNavigate } from "react-router-dom";
import "katex/dist/katex.min.css";

function renderMath(src: string) {
  const store: string[] = [];
  const keep = (html: string) => { store.push(html); return `@@M${store.length - 1}@@`; };
  let s = src.replace(/\$\$([\s\S]+?)\$\$/g, (_, m) => keep(tex(m, true))).replace(/\$([^$\n]+?)\$/g, (_, m) => keep(tex(m, false)));
  s = marked.parse(s, { async: false, breaks: false }) as string;
  return s.replace(/@@M(\d+)@@/g, (_, i) => store[+i]);
}
function tex(m: string, display: boolean) { try { return katex.renderToString(m, { displayMode: display, throwOnError: false }); } catch { return m; } }

const DROP = new Set(["SCRIPT", "IFRAME", "OBJECT", "EMBED", "STYLE", "LINK", "META", "BASE", "FORM", "INPUT", "BUTTON", "TEXTAREA",
  "SELECT", "FRAME", "FRAMESET", "SVG", "MATH", "VIDEO", "AUDIO", "SOURCE", "TEMPLATE", "DIALOG", "PORTAL", "NOSCRIPT"]);
const okUrl = (u: string) => /^(https?:\/\/|\/(?!\/)|#)/i.test(u.trim());

/** Lọc HTML do Markdown sinh ra: bỏ thẻ nguy hiểm, thuộc tính on*, URL javascript:/data:.
 *  strict (bio người dùng): chỉ giữ một danh sách thẻ an toàn, ảnh chỉ từ /api/media, không style/class. */
const STRICT = new Set(["P", "BR", "STRONG", "B", "EM", "I", "DEL", "S", "CODE", "PRE", "UL", "OL", "LI", "BLOCKQUOTE",
  "H1", "H2", "H3", "H4", "H5", "H6", "A", "IMG", "HR", "TABLE", "THEAD", "TBODY", "TR", "TH", "TD"]);
export function sanitize(html: string, strict = false) {
  const doc = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html");
  const walk = (el: Element) => {
    for (const c of Array.from(el.children)) {
      const tag = c.tagName;
      if (DROP.has(tag) && !(tag === "SVG" && !strict && c.closest(".katex")) && !(tag === "MATH" && !strict && c.closest(".katex"))) { c.remove(); continue; }
      if (strict && !STRICT.has(tag)) { c.replaceWith(...Array.from(c.childNodes)); continue; }
      for (const a of Array.from(c.attributes)) {
        const n = a.name.toLowerCase();
        const keep = strict ? ["href", "src", "alt", "title"].includes(n) : !n.startsWith("on") && n !== "srcdoc" && n !== "formaction";
        if (!keep) { c.removeAttribute(a.name); continue; }
        if ((n === "href" || n === "src" || n === "xlink:href") && !okUrl(a.value)) c.removeAttribute(a.name);
      }
      if (tag === "IMG") {
        const src = c.getAttribute("src") || "";
        if (strict && !/^\/api\/media\/[0-9a-f]{24}\.webp$/.test(src)) { c.remove(); continue; }
        c.setAttribute("loading", "lazy"); c.setAttribute("decoding", "async"); c.setAttribute("referrerpolicy", "no-referrer");
      }
      if (tag === "A") { const h = c.getAttribute("href") || ""; if (/^https?:/i.test(h)) { c.setAttribute("target", "_blank"); c.setAttribute("rel", "nofollow noopener noreferrer ugc"); } }
      walk(c);
    }
  };
  const root = doc.body.firstElementChild as Element; walk(root);
  return root.innerHTML;
}

export function Md({ text, className }: { text: string; className?: string }) {
  const nav = useNavigate();
  // liên kết nội bộ (/bai/..., /tao-de?...) chuyển trang trong ứng dụng; liên kết ngoài mở tab mới
  const click = (e: React.MouseEvent) => {
    const a = (e.target as HTMLElement).closest("a"); if (!a) return;
    const href = a.getAttribute("href") || "";
    if (href.startsWith("/")) { e.preventDefault(); nav(href); } else if (/^https?:/.test(href)) { a.target = "_blank"; a.rel = "noreferrer"; }
  };
  return <div className={"md " + (className || "")} onClick={click} dangerouslySetInnerHTML={{ __html: sanitize(renderMath(text || "")) }} />;
}

/** Bio người dùng: Markdown không công thức, lọc chặt, khung có chiều cao tối đa + “Xem thêm”. */
export function Bio({ text, clamp = true }: { text: string; clamp?: boolean }) {
  const nav = useNavigate(); const ref = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false); const [long, setLong] = useState(false);
  const html = sanitize(marked.parse(text || "", { async: false, breaks: true }) as string, true);
  useEffect(() => {
    const el = ref.current; if (!el) return;
    const f = () => setLong(el.scrollHeight > 380);
    f(); el.querySelectorAll("img").forEach(i => i.addEventListener("load", f));
  }, [html]);
  const click = (e: React.MouseEvent) => {
    const a = (e.target as HTMLElement).closest("a"); if (!a) return;
    const href = a.getAttribute("href") || "";
    if (href.startsWith("/")) { e.preventDefault(); nav(href); }
  };
  return <div className="biowrap">
    <div ref={ref} className={"md bio " + (clamp && !open ? "clamped" : "")} onClick={click} dangerouslySetInnerHTML={{ __html: html }} />
    {clamp && long && <button className="lnk small" onClick={() => setOpen(!open)}>{open ? "Thu gọn" : "Xem thêm"}</button>}
  </div>;
}
