"use client";

/**
 * Sign-in control (header).
 *
 * The Hub token is exchanged once for a short-lived HttpOnly, SameSite=Strict
 * session cookie via POST /api/auth/session; the token itself is never stored
 * in this browser and page scripts cannot read the cookie. Shortcuts, the Mac
 * daemon and curl can still send the token as a header.
 *
 * States shown: checking -> signed in -> session expired / sign in -> local
 * loopback mode (no token configured) or sign-in not configured.
 */
import { useCallback, useEffect, useState } from "react";
import {
  AUTH_STATE_EVENT,
  apiAuthStatus,
  apiSignIn,
  apiSignOut,
  errorMessage,
} from "@/lib/api";
import type { AuthStatus } from "@/lib/types";

function fmtDateTime(iso: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export default function HubToken() {
  const [status, setStatus] = useState<AuthStatus | null>(null);
  const [checked, setChecked] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const next = await apiAuthStatus();
      setStatus(next);
      setStatusError(null);
    } catch (err) {
      setStatusError(errorMessage(err));
    } finally {
      setChecked(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const onChange = () => {
      void refresh();
    };
    const onFocus = () => {
      void refresh();
    };
    window.addEventListener(AUTH_STATE_EVENT, onChange);
    window.addEventListener("focus", onFocus);
    return () => {
      window.removeEventListener(AUTH_STATE_EVENT, onChange);
      window.removeEventListener("focus", onFocus);
    };
  }, [refresh]);

  const openPanel = () => {
    setError(null);
    setOpen(true);
    void refresh();
  };

  const signIn = async () => {
    if (!value.trim()) {
      setError("Paste the Hub token (HEALTHVAULT_TOKEN from the Hub's .env).");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiSignIn(value.trim());
      setStatus({
        authenticated: res.authenticated,
        method: res.method ?? "cookie",
        token_configured: res.token_configured,
        expired: false,
        reason: "cookie",
        expires_at: res.expires_at,
      });
      setValue("");
      setOpen(false);
      // Reload so every view refetches with the new session cookie.
      window.location.reload();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const signOut = async () => {
    setBusy(true);
    setError(null);
    try {
      await apiSignOut();
      setStatus((prev) =>
        prev
          ? { ...prev, authenticated: false, method: null, expired: false, reason: "missing", expires_at: null }
          : prev,
      );
      setOpen(false);
      window.location.reload();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const tokenConfigured = status?.token_configured ?? true;
  const authenticated = status?.authenticated ?? false;
  const sessionExpires = fmtDateTime(status?.expires_at ?? null);

  let label = "Sign in";
  let aria = "Sign in to HealthVault";
  let title = "Sign in with the Hub token (HEALTHVAULT_TOKEN)";
  if (!checked) {
    label = "Checking sign-in…";
    aria = "Checking sign-in";
    title = "Checking sign-in state";
  } else if (status && !tokenConfigured) {
    label = authenticated ? "Local mode" : "Sign-in not configured";
    aria = authenticated ? "Local mode: no sign-in needed" : "Sign-in not configured";
    title = authenticated
      ? "HEALTHVAULT_TOKEN is not set; loopback access needs no sign-in"
      : "Set HEALTHVAULT_TOKEN in the Hub's .env to allow sign-in";
  } else if (authenticated) {
    label = "Signed in ✓";
    aria = "Signed in. Session settings";
    title = sessionExpires ? `Signed in — session expires ${sessionExpires}` : "Signed in";
  } else if (status?.expired) {
    label = "Session expired";
    aria = "Session expired. Sign in again";
    title = "Your Hub session expired — sign in again";
  }

  const pillClass =
    status?.token_configured && authenticated
      ? "border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100"
      : status?.token_configured && !authenticated && status?.expired
        ? "border-amber-400 bg-amber-50 text-amber-900 hover:bg-amber-100"
        : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50";

  return (
    <div className="relative shrink-0">
      <button
        type="button"
        aria-expanded={open}
        aria-label={aria}
        title={title}
        onClick={() => (open ? setOpen(false) : openPanel())}
        className={`shrink-0 rounded-full border px-2.5 py-1 text-xs font-semibold ${pillClass}`}
      >
        {label}
      </button>

      {open ? (
        <div
          role="dialog"
          aria-label="Hub sign-in"
          className="absolute right-0 top-full z-40 mt-1 w-80 max-w-[calc(100vw-1.5rem)] rounded-2xl border border-slate-200 bg-white p-3 text-left text-sm shadow-xl"
        >
          {!checked ? (
            <p className="text-slate-600">Checking sign-in…</p>
          ) : !status ? (
            <div className="space-y-2">
              <p className="font-semibold text-slate-900">Can&apos;t check sign-in</p>
              <p className="text-xs text-slate-600">{statusError}</p>
              <button
                type="button"
                onClick={() => void refresh()}
                className="min-h-10 rounded-lg border border-slate-300 px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Retry
              </button>
            </div>
          ) : !tokenConfigured ? (
            <div className="space-y-1.5">
              <p className="font-semibold text-slate-900">
                {authenticated ? "Local loopback mode" : "Sign-in not configured"}
              </p>
              <p className="text-xs text-slate-600">
                {authenticated
                  ? "HEALTHVAULT_TOKEN is not set on the Hub, so access from this machine needs no sign-in. Set a token before reaching the Hub from other devices."
                  : "No HEALTHVAULT_TOKEN is configured on the Hub, so this device is not on loopback and requests are rejected. Set HEALTHVAULT_TOKEN in the Hub's .env and restart it."}
              </p>
            </div>
          ) : authenticated ? (
            <div className="space-y-2">
              <p className="font-semibold text-slate-900">Signed in</p>
              <p className="text-xs text-slate-600">
                Short-lived session cookie (HttpOnly, SameSite=Strict). The Hub token is
                never stored in this browser.
              </p>
              {sessionExpires ? (
                <p className="text-xs text-slate-600">Session expires {sessionExpires}.</p>
              ) : null}
              {error ? (
                <p role="alert" className="text-xs text-red-700">
                  {error}
                </p>
              ) : null}
              <button
                type="button"
                aria-label="Sign out of HealthVault"
                onClick={() => void signOut()}
                disabled={busy}
                className="min-h-10 rounded-lg border border-slate-300 px-3 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
              >
                {busy ? "Signing out…" : "Sign out"}
              </button>
            </div>
          ) : (
            <form
              className="space-y-2"
              onSubmit={(e) => {
                e.preventDefault();
                void signIn();
              }}
            >
              <p className="font-semibold text-slate-900">
                {status.expired
                  ? "Session expired"
                  : status.reason === "invalid"
                    ? "Sign-in session no longer valid"
                    : "Sign in"}
              </p>
              <p className="text-xs text-slate-600">
                {status.expired
                  ? "Your session expired. Enter the Hub token to sign in again."
                  : status.reason === "invalid"
                    ? "Your saved session is no longer valid. Enter the Hub token to sign in again."
                    : "Sign in with the Hub token (HEALTHVAULT_TOKEN from the Hub's .env)."}
              </p>
              <label htmlFor="hub-token-input" className="block text-xs font-semibold text-slate-700">
                Hub token
              </label>
              <input
                id="hub-token-input"
                type="password"
                value={value}
                onChange={(e) => setValue(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") setOpen(false);
                }}
                placeholder="Paste Hub token"
                autoComplete="off"
                className="w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm outline-none focus:border-slate-900"
              />
              {error ? (
                <p role="alert" className="text-xs text-red-700">
                  {error}
                </p>
              ) : null}
              <div className="flex items-center gap-2">
                <button
                  type="submit"
                  disabled={busy}
                  className="min-h-10 rounded-lg bg-slate-900 px-3 text-xs font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
                >
                  {busy ? "Signing in…" : "Sign in"}
                </button>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  className="min-h-10 rounded-lg border border-slate-300 px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
              </div>
              <p className="text-[11px] text-slate-500">
                The token is exchanged for a short session cookie and is not stored in this
                browser.
              </p>
            </form>
          )}
        </div>
      ) : null}
    </div>
  );
}
