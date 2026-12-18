export const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000"
).replace(/\/$/, "");

export const HUB_OFFLINE_HINT =
  "Could not reach the HealthVault Hub. Make sure the Hub is running on the Windows laptop " +
  "(uvicorn app.main:app --host 127.0.0.1 --port 8000), that this device is on the same " +
  "Tailscale network, and that the Hub token (top right) matches HEALTHVAULT_TOKEN on the Hub.";

/**
 * Hub token handling.
 *
 * The token is a shared secret (HEALTHVAULT_TOKEN on the Hub). It is NEVER
 * baked into the build (no NEXT_PUBLIC_* secret): the user pastes it once
 * into the Hub token box in the header and it is kept in this browser's
 * localStorage, sent as the X-HealthVault-Token header on every API call.
 * When the Hub has no token configured it only accepts loopback clients,
 * so same-machine use works with no token at all.
 */
const TOKEN_STORAGE_KEY = "healthvault-token";

export function getHubToken(): string {
  if (typeof window === "undefined") return "";
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY) || "";
  } catch {
    return "";
  }
}

export function setHubToken(token: string): void {
  if (typeof window === "undefined") return;
  try {
    if (token.trim()) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, token.trim());
    } else {
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    /* storage unavailable (private mode): token lasts for this page only */
  }
}

export function hasHubToken(): boolean {
  return getHubToken().length > 0;
}

function authHeaders(): Record<string, string> {
  const token = getHubToken();
  return token ? { "X-HealthVault-Token": token } : {};
}

class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function fetchWithTimeout(
  path: string,
  init: RequestInit,
  timeoutMs: number,
): Promise<Response> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { ...authHeaders(), ...(init.headers || {}) },
      signal: controller.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiError(`The Hub took too long to respond (${Math.round(timeoutMs / 1000)}s).`, 0);
    }
    throw new ApiError(HUB_OFFLINE_HINT, 0);
  } finally {
    clearTimeout(timer);
  }
}

async function throwIfError(response: Response): Promise<void> {
  if (response.ok) return;
  let detail = `Hub returned HTTP ${response.status}`;
  try {
    const data = await response.json();
    if (data && typeof data.detail === "string") detail = data.detail;
  } catch {
    /* ignore */
  }
  if (response.status === 401 || response.status === 403) {
    detail += " Check the Hub token in the header matches HEALTHVAULT_TOKEN on the Hub.";
  }
  throw new ApiError(detail, response.status);
}

async function request<T>(path: string, init: RequestInit, timeoutMs: number): Promise<T> {
  const response = await fetchWithTimeout(path, init, timeoutMs);
  await throwIfError(response);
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

export function apiPatch<T>(path: string, body?: unknown, timeoutMs = 60000): Promise<T> {
  return request<T>(
    path,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body ?? {}),
    },
    timeoutMs,
  );
}

/**
 * Fetch a binary Hub resource (photo, report PDF) with the token header and
 * return an object URL for <img>/<a>. Plain <img src=".../api/media"> cannot
 * attach the header, so media must go through here. Caller must
 * URL.revokeObjectURL when done.
 */
export async function apiBlobUrl(path: string, timeoutMs = 60000): Promise<string> {
  const response = await fetchWithTimeout(path, { method: "GET", cache: "no-store" }, timeoutMs);
  await throwIfError(response);
  const blob = await response.blob();
  return URL.createObjectURL(blob);
}

export function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}
