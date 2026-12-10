import { useState } from "react";
import { api } from "../api";

type Explanation = { text: string; kind: "mẫu" | "viết lại" };

export function HintExplanation({ id }: { id?: string }) {
  const [result, setResult] = useState<Explanation>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const load = async () => {
    if (!id || result || loading) return;
    setError("");
    setLoading(true);
    try {
      setResult(await api<Explanation>(`/api/hints/${encodeURIComponent(id)}/explanation`));
    } catch (error) {
      setError(error instanceof Error ? error.message : "Không khả dụng");
    } finally {
      setLoading(false);
    }
  };

  return <details onToggle={event => { if (event.currentTarget.open) void load(); }}>
    <summary>Vì sao có gợi ý này?</summary>
    <div aria-live="polite">
      {!id && <p>Không khả dụng</p>}
      {loading && <p>Đang tải…</p>}
      {error && <p>{error}</p>}
      {result && <>
        <p>{result.text}</p>
        <small className="muted">{result.kind === "mẫu" ? "mẫu" : "viết lại từ bảng điểm"}</small>
      </>}
    </div>
  </details>;
}
