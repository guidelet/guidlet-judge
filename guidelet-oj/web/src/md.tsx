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

export function Md({ text, className }: { text: string; className?: string }) {
  const nav = useNavigate();
  // liên kết nội bộ (/bai/..., /tao-de?...) chuyển trang trong ứng dụng; liên kết ngoài mở tab mới
  const click = (e: React.MouseEvent) => {
    const a = (e.target as HTMLElement).closest("a"); if (!a) return;
    const href = a.getAttribute("href") || "";
    if (href.startsWith("/")) { e.preventDefault(); nav(href); } else if (/^https?:/.test(href)) { a.target = "_blank"; a.rel = "noreferrer"; }
  };
  return <div className={"md " + (className || "")} onClick={click} dangerouslySetInnerHTML={{ __html: renderMath(text || "") }} />;
}
