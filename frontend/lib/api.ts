import type { AuthStatus, SignInResponse } from "@/lib/types";

/**
 * Same-origin by default: the browser calls /api/... on the page's own origin
 * and the Next server proxies /api/* to the loopback Hub (see next.config.mjs).
 * Only the UI port needs `tailscale serve`, nothing device-specific is baked
 * into the build, and there are no CORS preflights. Set NEXT_PUBLIC_API_BASE
 * only if the UI and API live on different origins (it is build-time and must
 * never contain the token).
 */
export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE || "").replace(/\/$/, "");

export const HUB_OFFLINE_HINT =
  "Could not reach the HealthVault Hub. Make sure the Hub is running on the Windows laptop " +
  "(uvicorn app.main:app --host 127.0.0.1 --port 8000) and that this Next server can proxy " +
  "to it, that this device is on the same Tailscale network, and that you are signed in.";

/**
 * Session auth: the Hub token is exchanged once for a short-lived HttpOnly,
 * SameSite=Strict session cookie via POST /api/auth/session. The token is
 * never stored in this browser and page scripts cannot read the cookie; the
 * browser sends it automatically on same-origin /api requests (forwarded by
 * the Next proxy). Header tokens still work for Shortcuts and the Mac daemon.
 */
export const AUTH_SESSION_PATH = "/api/auth/session";
export const AUTH_LOGOUT_PATH = "/api/auth/logout";
export const AUTH_STATE_EVENT = "healthvault-auth-changed";

export function notifyAuthChanged(): void {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(AUTH_STATE_EVENT));
  }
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
      credentials: "same-origin",
      headers: { ...(init.headers || {}) },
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

async function throwIfError(response: Response, path: string): Promise<void> {
  if (response.ok) return;
  let detail = `Hub returned HTTP ${response.status}`;
  try {
    const data = await response.json();
    if (data && typeof data.detail === "string") detail = data.detail;
  } catch {
    /* ignore */
  }
  if (response.status === 401 || response.status === 403) {
    if (!path.startsWith("/api/auth/")) {
      // Let the header sign-in control refresh to “Session expired” / “Sign in”.
      notifyAuthChanged();
    }
    if (response.status === 401 && !path.startsWith("/api/auth/")) {
      detail += " Sign in again from the header (or check HEALTHVAULT_TOKEN on the Hub).";
    }
  }
  throw new ApiError(detail, response.status);
}

async function request<T>(path: string, init: RequestInit, timeoutMs: number): Promise<T> {
  const response = await fetchWithTimeout(path, init, timeoutMs);
  await throwIfError(response, path);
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

/** Fetch a text Hub resource (e.g. the exported visits .ics) with the session cookie. */
export async function apiText(path: string, timeoutMs = 60000): Promise<string> {
  const response = await fetchWithTimeout(path, { method: "GET", cache: "no-store" }, timeoutMs);
  await throwIfError(response, path);
  return await response.text();
}

/** Sign-in state for this request (used by the header control on load). */
export function apiAuthStatus(): Promise<AuthStatus> {
  return apiGet<AuthStatus>(AUTH_SESSION_PATH, 15000);
}

/** Exchange the Hub token for a short HttpOnly, SameSite=Strict session cookie. */
export function apiSignIn(token: string): Promise<SignInResponse> {
  return apiPost<SignInResponse>(AUTH_SESSION_PATH, { token }, 30000);
}

/** Clear the session cookie. */
export function apiSignOut(): Promise<{ signed_out: boolean }> {
  return apiPost<{ signed_out: boolean }>(AUTH_LOGOUT_PATH, {}, 30000);
}

/**
 * Fetch a binary Hub resource (photo, report PDF/HTML) with the session cookie
 * and return an object URL for <img>/<a>/window.open. Caller must
 * URL.revokeObjectURL when done.
 */
export async function apiBlobUrl(path: string, timeoutMs = 60000): Promise<string> {
  const response = await fetchWithTimeout(path, { method: "GET", cache: "no-store" }, timeoutMs);
  await throwIfError(response, path);
  const blob = await response.blob();
  return URL.createObjectURL(blob);
}

export function errorMessage(err: unknown): string {
  if (err instanceof Error) return err.message;
  return String(err);
}
