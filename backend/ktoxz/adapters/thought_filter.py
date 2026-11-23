"""Bộ lọc kênh suy nghĩ Gemma 4 dùng chung ở tầng adapter (A3).

Khi vLLM chưa bật `--reasoning-parser gemma4`, model Gemma 4 phát trực tiếp cặp thẻ
`<|channel>thought` ... `<channel|>` trong trường `content` (có thể tách qua nhiều chunk
stream). Bộ lọc này chỉ nhận đúng cặp thẻ đó, giữ nguyên mọi thẻ hoặc nội dung khác.
"""

from __future__ import annotations

GEMMA_THOUGHT_OPEN = "<|channel>thought"
GEMMA_THOUGHT_CLOSE = "<channel|>"


def _longest_prefix_suffix(text: str, marker: str) -> int:
    """Độ dài hậu tố dài nhất của `text` là tiền tố thực sự của `marker`."""
    max_len = min(len(text), len(marker) - 1)
    for length in range(max_len, 0, -1):
        if text.endswith(marker[:length]):
            return length
    return 0


class GemmaThoughtFilter:
    """Bộ lọc có trạng thái cho stream token: bỏ khối `<|channel>thought ... <channel|>`."""

    def __init__(self) -> None:
        self._in_thought = False
        self._buf = ""
        self._saw_thought = False

    @property
    def saw_thought(self) -> bool:
        """True nếu stream đã gặp ít nhất một thẻ mở `<|channel>thought`."""
        return self._saw_thought

    def feed(self, chunk: str) -> str:
        """Nhận thêm một mảnh text và trả phần nội dung hiển thị chắc chắn ngoài khối thought."""
        if not chunk:
            return ""
        self._buf += chunk
        out: list[str] = []
        while self._buf:
            if self._in_thought:
                close_idx = self._buf.find(GEMMA_THOUGHT_CLOSE)
                if close_idx != -1:
                    self._buf = self._buf[close_idx + len(GEMMA_THOUGHT_CLOSE) :]
                    self._in_thought = False
                    continue
                keep = _longest_prefix_suffix(self._buf, GEMMA_THOUGHT_CLOSE)
                self._buf = self._buf[len(self._buf) - keep :] if keep else ""
                break

            open_idx = self._buf.find(GEMMA_THOUGHT_OPEN)
            if open_idx != -1:
                if open_idx > 0:
                    out.append(self._buf[:open_idx])
                self._buf = self._buf[open_idx + len(GEMMA_THOUGHT_OPEN) :]
                self._in_thought = True
                self._saw_thought = True
                continue

            keep = _longest_prefix_suffix(self._buf, GEMMA_THOUGHT_OPEN)
            emit_len = len(self._buf) - keep
            if emit_len > 0:
                out.append(self._buf[:emit_len])
            self._buf = self._buf[emit_len:]
            break
        return "".join(out)

    def finish(self) -> str:
        """Xả phần đệm cuối stream; nếu đang dở trong khối thought chưa đóng thì bỏ."""
        if self._in_thought:
            self._buf = ""
            self._in_thought = False
            return ""
        tail = self._buf
        self._buf = ""
        return tail


def strip_gemma_thought(text: str) -> str:
    """Lọc toàn bộ khối `<|channel>thought ... <channel|>` khỏi chuỗi đầy đủ (non-stream)."""
    flt = GemmaThoughtFilter()
    return flt.feed(text) + flt.finish()
