import type { Metadata } from "next";
import { AssistantWorkspace } from "./AssistantClient";

export const metadata: Metadata = {
  title: "Trợ lý AI",
  description: "Trợ lý AI của KtoxzJudge — tra cứu bài tập, kết quả chấm, hàng đợi bằng ngôn ngữ tự nhiên.",
};

export default function AssistantPage() {
  return <AssistantWorkspace />;
}
