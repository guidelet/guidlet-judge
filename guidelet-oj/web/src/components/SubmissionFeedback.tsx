import { useState } from "react";
import { HintSource, Submission } from "../api";
import { Md } from "../md";

export const loadingHint = "Mô hình gợi ý đang nạp (vài phút); tạm dùng trợ lý chung";

export const hintReasons: Record<string, string> = {
  m2_not_ready: "M3 chưa sẵn sàng",
  m2_unavailable: "không lấy được trạng thái M3",
  m2_error: "lỗi M3",
  insufficient_evidence_shown: "chưa đủ bằng chứng",
  none: "Không có lý do chuyển",
};

export const hintLabels: Record<string, string> = {
  "m2:m2-hint-sealion-27b": "M2 SEA-LION 27B + QLoRA (A6000)",
  "m2:m2-hint-gemma4-e4b": "M2 Gemma 4 E4B + LoRA (A6000)",
  "fallback:agent": "Trợ lý chung",
};

export function HintCredit({ source }: { source: HintSource }) {
  const { served_by, label, fallback_reason } = source;
  const reason = fallback_reason && hintReasons[fallback_reason];
  const text = served_by === "fallback:agent"
    ? "Trợ lý chung trả lời" + (reason ? ` (${reason})` : "")
    : fallback_reason === "insufficient_evidence_shown"
      ? `${label} báo chưa đủ bằng chứng`
      : `Gợi ý do ${label} viết`;
  return <div className="small muted">{text}</div>;
}

export function SubmissionFeedback({ submission }: { submission: Submission }) {
  const key = "oj.hideAutoFeedback";
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(key) === "1"; } catch { return false; }
  });
  if (submission.status !== "done") return null;
  const { feedback, learner, learner_before } = submission;
  const statusText = {
    pending: "Đang tạo gợi ý…",
    error: "Không tạo được gợi ý tự động.",
    skipped_busy: "Hàng đợi gợi ý đang bận.",
    skipped_limit: "Đã đạt giới hạn gợi ý tự động trong giờ.",
  };
  const confidence = learner && (learner.theta_sd <= 0.35 ? "cao" : learner.theta_sd <= 0.55 ? "vừa" : "thấp");
  return <>
    {feedback && feedback.status !== "none" && <section className="card" style={{ margin: "10px 0" }}>
      <b>Gợi ý tự động (mức 1)</b>{" "}
      <button className="btn ghost small" aria-expanded={!hidden} onClick={() => {
        try { localStorage.setItem(key, hidden ? "0" : "1"); } catch {}
        setHidden(!hidden);
      }}>{hidden ? "Hiện gợi ý tự động" : "Ẩn gợi ý tự động"}</button>
      {!hidden && (feedback.status === "ready" ? <>
        <Md text={feedback.hint || ""} />
        {feedback.served_by && <HintCredit source={{
          served_by: feedback.served_by,
          label: hintLabels[feedback.served_by] || feedback.served_by,
          fallback_reason: feedback.fallback_reason,
          latency_s: feedback.latency_s,
        }} />}
      </> : <p className="small muted" role="status">{statusText[feedback.status]}</p>)}
    </section>}
    {learner && <section className="card" aria-label="Ước lượng trình độ" style={{ margin: "10px 0" }}>
      {learner.confident ? <>
        <b>{learner.level} · {learner.level_name}</b>
        {learner_before?.confident && learner.level >= learner_before.level &&
          <div className="small muted">{learner.level > learner_before.level ? `Lên cấp từ ${learner_before.level}` : "Giữ cấp"}</div>}
        {learner_before?.confident && learner.level < learner_before.level &&
          <div className="small muted">Cấp trước đó {learner_before.level}</div>}
        {learner_before && !learner_before.confident && <div className="small muted">Đã đủ dữ liệu để xếp cấp</div>}
        {learner.progress_to_next !== null && <div className="small">
          <label>Tiến độ tới cấp kế tiếp{" "}
            <progress value={learner.progress_to_next} max={1}>{Math.round(learner.progress_to_next * 100)}%</progress>
          </label>
        </div>}
      </> : <b>Chưa đủ dữ liệu để xếp cấp ({learner.n_obs}/{learner.min_obs} lần nộp có ý nghĩa)</b>}
      <div className="small muted">Độ tin cậy {confidence}</div>
      <div className="small muted">Ước lượng từ mô hình PFA, chỉ mang tính tham khảo</div>
    </section>}
  </>;
}
