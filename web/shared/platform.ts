// Client nền tảng v2: backend FastAPI :8084, cookie session + CSRF double-submit.

export const PLATFORM_API =
  process.env.NEXT_PUBLIC_PLATFORM_API_URL ||
  (typeof window === "undefined"
    ? "http://localhost:8084"
    : `${window.location.protocol}//${window.location.hostname}:8084`);

export function csrfToken(): string {
  if (typeof document === "undefined") return "";
  const match = document.cookie.match(/(?:^|;\s*)ktoxz_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

/** fetch sang platform kèm credentials + CSRF cho mutation. */
export async function platformFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }
  const method = (init.method || "GET").toUpperCase();
  if (method !== "GET" && method !== "HEAD") {
    const token = csrfToken();
    if (token) headers.set("x-csrf-token", token);
  }
  return fetch(`${PLATFORM_API}${path}`, { credentials: "include", ...init, headers });
}
