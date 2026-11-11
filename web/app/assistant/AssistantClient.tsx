"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { FormEvent, useEffect, useRef, useState } from "react";
import { PLATFORM_API, platformFetch } from "@/shared/platform";
import "./assistant.css";

type Thread = { id: string; title: string; activeRunId: string | null; updatedAt: string };
type Message = { id: string; role: "user" | "assistant"; content: string; status: string };
type ToolEvent = { key: string; name: string; state: "running" | "finished"; summary?: string };
type Me = { username: string } | null;

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await platformFetch(path, init);
  const payload = (await response.json()) as T & { error?: { message?: string } };
  if (!response.ok) throw new Error(payload?.error?.message || "Yêu cầu thất bại");
  return payload;
}

export function AssistantWorkspace() {
  const [me, setMe] = useState<Me>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [threads, setThreads] = useState<Thread[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [streamText, setStreamText] = useState("");
  const [toolEvents, setToolEvents] = useState<ToolEvent[]>([]);
  const [runningRunId, setRunningRunId] = useState<string | null>(null);
  const [runStatus, setRunStatus] = useState("");
  const [error, setError] = useState("");
  const sourceRef = useRef<EventSource | null>(null);
  const logRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    platformFetch("/api/v1/auth/me")
      .then((r) => r.json())
      .then((d: { user?: Me }) => {
        if (!d.user) window.location.replace("/login?returnTo=/assistant");
        else setMe(d.user);
      })
      .catch(() => window.location.replace("/login?returnTo=/assistant"))
      .finally(() => setAuthChecked(true));
  }, []);

  async function refreshThreads() {
    try {
      const data = await api<{ threads: Thread[] }>("/api/v1/assistant/threads");
      setThreads(data.threads);
      return data.threads;
    } catch {
      return [];
    }
  }

  useEffect(() => {
    if (authChecked && me) void refreshThreads();
  }, [authChecked, me]);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [messages, streamText, toolEvents]);

  function closeStream() {
    sourceRef.current?.close();
    sourceRef.current = null;
  }

  function openRun(runId: string) {
    closeStream();
    setRunningRunId(runId);
    setRunStatus("Đang suy nghĩ…");
    const source = new EventSource(
      `${PLATFORM_API}/api/v1/assistant/runs/${runId}/events`,
      { withCredentials: true }
    );
    sourceRef.current = source;
    source.addEventListener("token_delta", (event) => {
      const data = JSON.parse((event as MessageEvent).data) as { text?: string };
      setStreamText((prev) => prev + (data.text || ""));
    });
    source.addEventListener("tool_started", (event) => {
      const data = JSON.parse((event as MessageEvent).data) as { tool_call_id?: string; name?: string };
      setToolEvents((prev) => [
        ...prev,
        { key: data.tool_call_id || String(prev.length), name: data.name || "tool", state: "running" },
      ]);
    });
    source.addEventListener("tool_finished", (event) => {
      const data = JSON.parse((event as MessageEvent).data) as {
        tool_call_id?: string; name?: string; summary?: string;
      };
      setToolEvents((prev) =>
        prev.map((t) =>
          t.key === data.tool_call_id || t.name === data.name
            ? { ...t, state: "finished", summary: data.summary }
            : t
        )
      );
    });
    const finish = () => {
      closeStream();
      setRunningRunId(null);
      setStreamText("");
      setToolEvents([]);
      setRunStatus("");
      if (selectedId) void loadThread(selectedId, false);
      void refreshThreads();
    };
    source.addEventListener("run_completed", finish);
    source.addEventListener("run_failed", (event) => {
      const data = JSON.parse((event as MessageEvent).data) as { error?: string };
      setError(data.error || "Lượt chạy thất bại.");
      finish();
    });
    source.addEventListener("run_cancelled", finish);
    source.onerror = () => {
      // ES tự reconnect; nếu run đã kết thúc phía server, stream sẽ đóng — kiểm tra lại
      if (runningRunId === runId) setRunStatus("Kết nối gián đoạn — đang thử lại…");
    };
  }

  async function loadThread(threadId: string, resume = true) {
    try {
      const data = await api<{
        thread: Thread; messages: Message[];
        activeRun: { id: string; status: string } | null;
      }>(`/api/v1/assistant/threads/${threadId}`);
      setMessages(data.messages);
      setError("");
      if (resume && data.activeRun && ["queued", "running"].includes(data.activeRun.status)) {
        openRun(data.activeRun.id);
      } else {
        setRunningRunId(null);
      }
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Không tải được hội thoại");
    }
  }

  function selectThread(threadId: string) {
    closeStream();
    setSelectedId(threadId);
    setStreamText("");
    setToolEvents([]);
    setMessages([]);
    void loadThread(threadId);
  }

  async function newThread() {
    try {
      const data = await api<{ thread: Thread }>("/api/v1/assistant/threads", {
        method: "POST",
        body: JSON.stringify({}),
      });
      await refreshThreads();
      selectThread(data.thread.id);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Không tạo được hội thoại");
    }
  }

  async function deleteThread(threadId: string) {
    try {
      await api(`/api/v1/assistant/threads/${threadId}`, { method: "DELETE" });
      if (selectedId === threadId) {
        closeStream();
        setSelectedId(null);
        setMessages([]);
      }
      await refreshThreads();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Không xóa được");
    }
  }

  async function stopRun() {
    if (!runningRunId) return;
    try {
      await api(`/api/v1/assistant/runs/${runningRunId}/cancel`, { method: "POST" });
      setRunStatus("Đang dừng…");
    } catch {
      setError("Không dừng được lượt chạy");
    }
  }

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedId || runningRunId) return;
    const form = event.currentTarget;
    const textarea = form.elements.namedItem("content") as HTMLTextAreaElement | null;
    const content = (textarea?.value || "").trim();
    if (!content) return;
    if (textarea) textarea.value = "";
    setMessages((prev) => [
      ...prev,
      { id: `local-${Date.now()}`, role: "user", content, status: "final" },
    ]);
    try {
      const data = await api<{ run: { id: string } }>(
        `/api/v1/assistant/threads/${selectedId}/messages`,
        { method: "POST", body: JSON.stringify({ content }) }
      );
      openRun(data.run.id);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Không gửi được tin nhắn");
    }
  }

  if (!authChecked) return null;

  const running = Boolean(runningRunId);

  return (
    <main style={{ padding: "18px 16px 30px" }}>
      <div className="assistant-shell">
        <aside className="assistant-side">
          <h2>Hội thoại</h2>
          <button type="button" className="new-thread-btn" onClick={newThread}>+ Hội thoại mới</button>
          <div className="thread-list">
            {threads.map((thread) => (
              <div
                key={thread.id}
                className={`thread-item ${thread.id === selectedId ? "thread-item--active" : ""}`}
                onClick={() => selectThread(thread.id)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => e.key === "Enter" && selectThread(thread.id)}
              >
                <span>{thread.title}</span>
                <button
                  type="button"
                  className="del"
                  title="Xóa hội thoại"
                  onClick={(e) => { e.stopPropagation(); void deleteThread(thread.id); }}
                >×</button>
              </div>
            ))}
            {!threads.length ? <p className="msg--hint">Chưa có hội thoại nào.</p> : null}
          </div>
        </aside>

        <section className="assistant-main">
          {error ? <div className="run-status" style={{ color: "var(--red)" }}>{error}</div> : null}
          <div className="assistant-log" ref={logRef}>
            {selectedId === null ? (
              <div className="assistant-empty">
                <h1>Trợ lý AI KtoxzJudge</h1>
                <p>Hỏi về bài tập, kết quả chấm, hàng đợi, job sinh testcase —
                trợ lý sẽ tra cứu dữ liệu thật qua công cụ rồi trả lời.</p>
              </div>
            ) : (
              messages.map((message) =>
                message.role === "user" ? (
                  <div key={message.id} className="msg msg--user">{message.content}</div>
                ) : message.content ? (
                  <div key={message.id} className="msg msg--assistant">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
                  </div>
                ) : null
              )
            )}
            {streamText ? (
              <div className="msg msg--assistant">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{streamText}</ReactMarkdown>
              </div>
            ) : null}
            {toolEvents.length ? (
              <div className="tool-strip">
                {toolEvents.map((tool) => (
                  <div key={tool.key} className="tool-chip">
                    <b>{tool.name}</b>
                    <span className="tool-state">
                      {tool.state === "running" ? "đang chạy…" : "xong"}
                    </span>
                    {tool.summary ? <span>· {tool.summary.slice(0, 90)}</span> : null}
                  </div>
                ))}
              </div>
            ) : null}
            {running && !streamText && !toolEvents.length ? (
              <p className="msg--hint">{runStatus || "Đang xử lý…"}</p>
            ) : null}
          </div>

          {running ? <div className="run-status">{runStatus}</div> : null}

          <form className="composer" onSubmit={send}>
            <textarea
              name="content"
              placeholder={selectedId ? "Hỏi trợ lý…" : "Tạo hội thoại để bắt đầu"}
              disabled={!selectedId || running}
              rows={2}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void formSubmit(e.currentTarget.form);
                }
              }}
            />
            {running ? (
              <button type="button" className="stop-btn" onClick={stopRun}>Dừng</button>
            ) : (
              <button type="submit" className="send-btn" disabled={!selectedId}>Gửi</button>
            )}
          </form>
        </section>
      </div>
    </main>
  );
}

function formSubmit(form: HTMLFormElement | null) {
  form?.requestSubmit();
}

