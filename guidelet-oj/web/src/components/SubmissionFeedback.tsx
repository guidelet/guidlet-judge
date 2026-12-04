import { useEffect, useState } from "react";
import { Diagnosis, HintSource, Knowledge, Quality, Submission, SubmissionReport, VERDICT_VI } from "../api";
import { Md } from "../md";
import { HintExplanation } from "./HintExplanation";

export const loadingHint = "Mô hình gợi ý đang nạp (vài phút); tạm dùng trợ lý chung";

export const hintReasons: Record<string, string> = {
  m2_not_ready: "M3 chưa sẵn sàng",
  m2_unavailable: "không lấy được trạng thái M3",
  no_reference: "Chưa có lời giải tham chiếu",
  parse_error: "không đọc được JSON từ mô hình gợi ý",
  m2_error: "lỗi M3",
  insufficient_evidence_shown: "chưa đủ bằng chứng",
  none: "Không có lý do chuyển",
};

export const hintLabels: Record<string, string> = {
  "m2:m2-hint-sealion-27b": "M2 SEA-LION 27B + QLoRA (A6000)",
  "m2:m2-hint-gemma4-e4b": "M2 Gemma 4 E4B + LoRA (A6000)",
  "fallback:agent": "Trợ lý chung",
  agent: "Trợ lý chung",
  "agent+ref": "Tầng Hướng giải",
  "m2+agent": "Trợ lý chung dựa trên gợi ý M3",
};

export function HintCredit({ source }: { source: HintSource }) {
  const { served_by, label, fallback_reason } = source;
  const reason = fallback_reason && hintReasons[fallback_reason];
  if (served_by === "agent+ref") {
    return <div className="small muted">Hướng giải ({source.approach_stage}){reason ? ` · ${reason}` : ""}</div>;
  }
  const text = served_by === "m2+agent" ? "Trợ lý chung giải thích dựa trên gợi ý M3" : served_by === "fallback:agent" || served_by === "agent"
    ? "Trợ lý chung trả lời" + (reason ? ` (${reason})` : "")
    : fallback_reason === "insufficient_evidence_shown"
      ? `${label} báo chưa đủ bằng chứng`
      : `Gợi ý do ${label} viết`;
  return <div className="small muted">{text}</div>;
}

const autoHintKey = "oj.hideAutoFeedback";
const autoHintEvent = "oj-auto-hint-visibility";

function readAutoHidden() {
  try { return localStorage.getItem(autoHintKey) === "1"; } catch { return false; }
}

export function useAutoHintVisibility() {
  const [hidden, setHidden] = useState(readAutoHidden);
  useEffect(() => {
    const sync = () => setHidden(readAutoHidden());
    const syncHere = (event: Event) => setHidden((event as CustomEvent<boolean>).detail);
    window.addEventListener("storage", sync);
    window.addEventListener(autoHintEvent, syncHere);
    return () => {
      window.removeEventListener("storage", sync);
      window.removeEventListener(autoHintEvent, syncHere);
    };
  }, []);
  const change = (next: boolean) => {
    try { localStorage.setItem(autoHintKey, next ? "1" : "0"); } catch {}
    window.dispatchEvent(new CustomEvent(autoHintEvent, { detail: next }));
  };
  return [hidden, change] as const;
}

export function SubmissionFeedback({ submission }: { submission: Submission }) {
  const [hidden, setHidden] = useAutoHintVisibility();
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
    {feedback && (feedback.status !== "none" || feedback.report?.has_hint) && (submission.verdict !== "AC" && submission.verdict !== "CE") && <section className="card" style={{ margin: "10px 0" }}>
      <b>Gợi ý tự động (mức 1)</b>{" "}
      <button className="btn ghost small" aria-expanded={!hidden} onClick={() => setHidden(!hidden)}>{hidden ? "Hiện gợi ý tự động" : "Ẩn gợi ý tự động"}</button>
      {!hidden && (feedback.status === "ready" ? <>
        <Md text={feedback.hint || ""} />
        {feedback.served_by && <HintCredit source={{
          served_by: feedback.served_by,
          label: hintLabels[feedback.served_by] || feedback.served_by,
          fallback_reason: feedback.fallback_reason,
          latency_s: feedback.latency_s,
        }} />}
        {submission.xai_enabled && <HintExplanation key={submission.id} id={feedback.explanation_id} />}
      </> : <p className="small muted" role="status">{feedback.report?.hint_unavailable || (feedback.status !== "none" && statusText[feedback.status])}</p>)}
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


export function CodeQuality({ quality }: { quality: Quality }) {
  return <section aria-label="Chất lượng code">
    <b>Chất lượng code (ước lượng, Barem {quality.rubric})</b>
    <table className="t"><thead><tr><th>Tiêu chí</th><th>Mức</th><th>Bằng chứng</th></tr></thead>
      <tbody>{(["B1", "B2", "B3"] as const).map(key => {
        const row = quality[key];
        return <tr key={key}><th scope="row">{key}</th><td>{row.level ?? "Chưa xác định"}</td>
          <td>{row.evidence.slice(0, 3).map(({ line, end, note }, index) =>
            <div key={index}>Dòng {line}{end && end !== line ? `–${end}` : ""} · {note}</div>)}</td></tr>;
      })}</tbody></table>
    {!!quality.B3.template_lines?.length && <p className="small muted">
      Vùng nghi template, bỏ qua · Dòng {quality.B3.template_lines.join(", ")}
    </p>}
    <p className="small muted">Đây là ước lượng tự động, có thể sai; không dùng làm điểm chính thức.</p>
  </section>;
}

function diagnosisSummary({ signals }: Diagnosis) {
  const level = /^L([1-5])$/.exec(signals.S2);
  const concepts = level ? `Khái niệm thể hiện trong bài: mức ${level[1]}`
    : "Chưa xác định được mức khái niệm thể hiện trong bài";
  const result = signals.S4;
  const outcome = result?.group === "đạt" ? "bài làm đạt"
    : result?.group === "lỗi thật" ? "bài làm có lỗi"
    : result?.group === "chưa tối ưu" ? "bài làm vượt giới hạn thời gian hoặc bộ nhớ"
    : "chưa có kết quả chấm để phân loại";
  const tests = result?.pass_band === "< 50%" ? "qua dưới một nửa số bài kiểm tra"
    : result?.pass_band === "≥ 50%" ? "qua ít nhất một nửa số bài kiểm tra" : "";
  return [concepts, outcome, tests].filter(Boolean).join(" · ");
}

export function SubmissionDiagnosis({ diagnosis, knowledge, wording }: {
  diagnosis: Diagnosis; knowledge?: Knowledge | null; wording?: string;
}) {
  return <section aria-label="Chẩn đoán bài nộp">
    <b>Chẩn đoán bài nộp (Thang C, rút gọn)</b>
    <p title={wording || `S2: ${diagnosis.signals.S2}`}>{diagnosisSummary(diagnosis)}</p>
    <p>Mức kiến thức thể hiện (ước lượng) · {knowledge?.level || "Chưa đủ bài để kết luận"}</p>
    <p className="small muted">Ước lượng từ một bài nộp, chưa hiệu chỉnh; không dùng để kết luận trình độ.</p>
  </section>;
}

const feedbackCriteria = {
  B1: "Cấu trúc và phân rã",
  B2: "Đặt tên và độ rõ",
  B3: "Trình bày",
} as const;

const feedbackLevels = {
  1: "Có vấn đề ở nhiều chỗ",
  2: "Chưa đạt ở một vài chỗ",
  3: "Đạt",
  4: "Vượt mức cần thiết",
} as const;

const criteria = ["B1", "B2", "B3"] as const;

export function improvementEvidence(quality?: Quality | null) {
  if (!quality) return [];
  return ([1, 2] as const).flatMap(level => criteria
    .filter(key => quality[key].level === level)
    .flatMap(key => quality[key].evidence.map((evidence, index) => ({ ...evidence, key, index }))));
}

function lineRanges(lines: number[]) {
  const ranges: { start: number; end: number }[] = [];
  for (const line of [...new Set(lines)].sort((a, b) => a - b)) {
    const last = ranges[ranges.length - 1];
    if (last && line === last.end + 1) last.end = line;
    else ranges.push({ start: line, end: line });
  }
  return ranges.map(({ start, end }) => start === end ? start : `${start}–${end}`).join(", ");
}

export function AssistantSubmissionReport({ report, at, xaiEnabled }: { report: SubmissionReport; at?: number; xaiEnabled?: boolean }) {
  const [hidden, setHidden] = useAutoHintVisibility();
  const time = at ? new Intl.DateTimeFormat("vi-VN", { hour: "2-digit", minute: "2-digit" }).format(at * 1000) : "";
  const heading = ["Phản hồi lần nộp", time].filter(Boolean).join(" ");
  const verdict = VERDICT_VI[report.verdict] || report.verdict;
  const estimate = report.learner;
  const quality = report.quality;
  const issues = improvementEvidence(quality);
  const issueLine = ({ line, end, note, key, index }: typeof issues[number]) =>
    <li key={`${key}-${index}`}>Dòng {line}{end && end !== line ? `–${end}` : ""} · {note}</li>;
  const diagnostic = report.diagnosis
    ? diagnosisSummary(report.diagnosis)
    : `${verdict} · ${report.wording?.tests || `${report.passed}/${report.total} test`}${report.first_failed_test != null ? ` · Test ẩn sai đầu tiên #${report.first_failed_test}` : ""}`;

  return <article aria-label={heading}>
    <div className="workspace-feedback-title"><strong>{heading}</strong><span className={`v ${report.verdict}`} title={verdict}>{report.verdict}</span></div>
    <p className="workspace-feedback-summary" title={report.diagnosis && (report.wording?.diagnosis || `S2: ${report.diagnosis.signals.S2}`) || undefined}>{diagnostic}</p>
    {issues.length > 0 && <section aria-label="Cần sửa nhanh">
      <strong>Cần sửa</strong>
      <ul>{issues.slice(0, 3).map(issueLine)}</ul>
      {issues.length > 3 && <p>và {issues.length - 3} mục khác</p>}
      <p className="small muted">Ước lượng tự động, có thể sai; không dùng làm điểm chính thức.</p>
    </section>}
    <details className="workspace-feedback-details">
      <summary>Chi tiết phản hồi</summary>
      <section aria-label="Cần sửa">
        <strong>Cần sửa</strong>
        {issues.length > 0 ? <ul>{issues.map(issueLine)}</ul>
          : <p>{quality ? "Không phát hiện vấn đề rõ ràng về trình bày và cấu trúc." : "Chưa có đánh giá chất lượng code."}</p>}
      </section>
      <details>
        <summary>Trình độ ước lượng</summary>
        <p title={estimate?.confident ? estimate.level : undefined}>Trình độ ước lượng: {estimate?.confident ? estimate.level_name
          : estimate ? `Chưa đủ dữ liệu (${estimate.n_obs}/${estimate.min_obs})` : "Chưa đủ dữ liệu"}</p>
        {report.diagnosis && <p className="small muted">Ước lượng từ một bài nộp, chưa hiệu chỉnh; không dùng để kết luận trình độ.</p>}
      </details>
      <details>
        <summary>Chất lượng code</summary>
        {quality ? <>
          <dl className="workspace-feedback-scores">{criteria.map(key => {
            const level = quality[key].level;
            return <div key={key} title={typeof level === "number" ? `${key} · ${level}` : key}>
              <dt>{feedbackCriteria[key]}</dt>
              <dd>{typeof level === "number" ? feedbackLevels[level] : "Chưa đủ căn cứ để đánh giá"}</dd>
            </div>;
          })}</dl>
          <p className="small muted">Đây là ước lượng tự động, có thể sai; không dùng làm điểm chính thức.</p>
          <p className="small muted">Barem {quality.rubric}</p>
        </> : <p className="small muted">Chưa đủ căn cứ để đánh giá</p>}
      </details>
      <details>
        <summary>Bằng chứng theo dòng</summary>
        {quality && criteria.flatMap(key => quality[key].evidence.map(({ line, end, note }, index) =>
          <p key={`${key}-${index}`}>{feedbackCriteria[key]} · Dòng {line}{end && end !== line ? `–${end}` : ""} · {note}</p>))}
        {!!quality?.B3.template_lines?.length && <p className="small muted">
          Dòng {lineRanges(quality.B3.template_lines)} là phần mẫu có sẵn nên không được chấm
        </p>}
        {!criteria.some(key => quality?.[key].evidence.length) && <p className="small muted">Chưa có bằng chứng theo dòng.</p>}
        {report.has_hint && <div><b>Gợi ý tự động (mức 1)</b>{" "}
          <button className="btn ghost small" aria-expanded={!hidden} onClick={() => setHidden(!hidden)}>
            {hidden ? "Hiện gợi ý tự động" : "Ẩn gợi ý tự động"}
          </button>
          {!hidden && (report.hint ? <><Md text={report.hint} />{xaiEnabled && <HintExplanation id={report.explanation_id} />}</> : <p>{report.hint_unavailable}</p>)}
        </div>}
        {report.wording?.next && <p className="small muted">{report.wording.next}</p>}
      </details>
    </details>
  </article>;
}
