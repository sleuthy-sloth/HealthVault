export const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000"
).replace(/\/$/, "");

export const HUB_OFFLINE_HINT =
  "Could not reach the HealthVault Hub. Make sure the Hub is running on the Windows laptop " +
  "(uvicorn app.main:app on port 8000) and that this device is on the same Tailscale network.";

class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit, timeoutMs: number): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, signal: controller.signal });
  } catch (err) {
    clearTimeout(timer);
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(`The Hub took too long to respond (${Math.round(timeoutMs / 1000)}s).`, 0);
    }
    throw new ApiError(HUB_OFFLINE_HINT, 0);
  }
  clearTimeout(timer);

  if (!response.ok) {
    let detail = `Hub returned HTTP ${response.status}`;
    try {
      const data = await response.json();
      if (data && typeof data.detail === "string") detail = data.detail;
    } catch {
      /* ignore */
    }
    throw new ApiError(detail, response.status);
  }
  return (await response.json()) as T;
}

export function apiGet<T>(path: string, timeoutMs = 30000): Promise<T> {
  return request<T>(path, { method: "GET", cache: "no-store" }, timeoutMs);
}

export function apiPost<T>(path: string, body?: unknown, timeoutMs = 180000): Promise<T> {
  return request<T>(
    path,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body ?? {}),
    },
    timeoutMs,
  );
}

export function apiUpload<T>(path: string, form: FormData, timeoutMs = 300000): Promise<T> {
  return request<T>(path, { method: "POST", body: form }, timeoutMs);
}

export function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}
