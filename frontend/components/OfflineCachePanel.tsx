"use client";

/**
 * Offline cache settings drawer: enable/disable the optional passcode lock,
 * lock the cache now, or clear cached reports from this browser.
 */
import { useEffect, useRef, useState } from "react";
import { errorMessage } from "@/lib/api";
import {
  IDLE_LOCK_EVENT,
  IDLE_LOCK_MINUTES_OPTIONS,
  clampIdleMinutes,
  readIdleLockSettings,
  saveIdleLockSettings,
  type IdleLockSettings,
} from "@/lib/idleLock";
import { MIN_CACHE_PASSCODE_CHARS, webCryptoAvailable } from "@/lib/offlineCache";

interface Props {
  enabled: boolean;
  locked: boolean;
  cachedCount: number;
  onClose: () => void;
  onSetPasscode: (passcode: string) => Promise<void>;
  onLockNow: () => void;
  onRemovePasscode: () => Promise<void>;
  onClearCached: () => number;
}

export default function OfflineCachePanel({
  enabled,
  locked,
  cachedCount,
  onClose,
  onSetPasscode,
  onLockNow,
  onRemovePasscode,
  onClearCached,
}: Props) {
  const [passcode, setPasscode] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [idleSettings, setIdleSettings] = useState<IdleLockSettings>(() =>
    readIdleLockSettings(),
  );
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const cryptoOk = webCryptoAvailable();

  useEffect(() => {
    const sync = () => setIdleSettings(readIdleLockSettings());
    window.addEventListener(IDLE_LOCK_EVENT, sync);
    return () => window.removeEventListener(IDLE_LOCK_EVENT, sync);
  }, []);

  const updateIdle = (patch: Partial<IdleLockSettings>) => {
    setIdleSettings(saveIdleLockSettings({ ...idleSettings, ...patch }));
  };

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const submitPasscode = async () => {
    setError(null);
    setMessage(null);
    if (!cryptoOk) {
      setError("Encrypted cache needs WebCrypto — open the UI over HTTPS or localhost.");
      return;
    }
    if (passcode.length < MIN_CACHE_PASSCODE_CHARS) {
      setError(`Use a passcode of at least ${MIN_CACHE_PASSCODE_CHARS} characters.`);
      return;
    }
    if (passcode !== confirm) {
      setError("The passcodes do not match.");
      return;
    }
    setBusy(true);
    try {
      await onSetPasscode(passcode);
      setPasscode("");
      setConfirm("");
      setMessage("Passcode set — cached reports are now encrypted.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const lockNow = () => {
    setError(null);
    onLockNow();
    setMessage("Cache locked. Cached reports need the passcode to open.");
  };

  const removePasscode = async () => {
    setError(null);
    setMessage(null);
    setBusy(true);
    try {
      await onRemovePasscode();
      setMessage("Passcode removed — cached reports are stored unencrypted again.");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const clear = () => {
    setError(null);
    const n = onClearCached();
    setMessage(
      n > 0
        ? `Cleared ${n} cached report${n === 1 ? "" : "s"}.`
        : "No cached reports to clear.",
    );
  };

  const stateLabel = !enabled ? "Unencrypted" : locked ? "Locked" : "Unlocked";
  const stateClass = !enabled
    ? "bg-slate-100 text-slate-700"
    : locked
      ? "bg-amber-100 text-amber-900"
      : "bg-emerald-100 text-emerald-900";

  return (
    <>
      <button
        type="button"
        aria-label="Close offline cache settings"
        onClick={onClose}
        className="fixed inset-0 z-30 cursor-default bg-slate-900/20"
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Offline cache settings"
        className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-slate-300 bg-white shadow-2xl"
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
          <div>
            <h2 className="text-base font-bold">Offline cache</h2>
            <span
              className={`mt-1 inline-block rounded-full px-2 py-0.5 text-[11px] font-bold uppercase tracking-wide ${stateClass}`}
            >
              {stateLabel}
            </span>
          </div>
          <button
            type="button"
            ref={closeRef}
            onClick={onClose}
            className="min-h-10 rounded-lg border border-slate-300 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            Close
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4 text-sm">
          {!enabled ? (
            <section className="space-y-2">
              <p className="text-slate-700">
                Cached reports are stored unencrypted in this browser for offline use. Set an
                optional passcode to encrypt them with WebCrypto (AES-GCM, key derived with
                PBKDF2-SHA256).
              </p>
              <form
                className="space-y-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  void submitPasscode();
                }}
              >
                <div>
                  <label
                    htmlFor="cache-set-passcode"
                    className="block text-xs font-semibold text-slate-700"
                  >
                    New cache passcode
                  </label>
                  <input
                    id="cache-set-passcode"
                    type="password"
                    value={passcode}
                    onChange={(e) => setPasscode(e.target.value)}
                    autoComplete="new-password"
                    disabled={!cryptoOk || busy}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm outline-none focus:border-slate-900 disabled:bg-slate-50"
                  />
                </div>
                <div>
                  <label
                    htmlFor="cache-confirm-passcode"
                    className="block text-xs font-semibold text-slate-700"
                  >
                    Confirm passcode
                  </label>
                  <input
                    id="cache-confirm-passcode"
                    type="password"
                    value={confirm}
                    onChange={(e) => setConfirm(e.target.value)}
                    autoComplete="new-password"
                    disabled={!cryptoOk || busy}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-2 py-1.5 text-sm outline-none focus:border-slate-900 disabled:bg-slate-50"
                  />
                </div>
                <button
                  type="submit"
                  disabled={!cryptoOk || busy}
                  className="min-h-11 rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
                >
                  {busy ? "Setting passcode…" : "Set passcode"}
                </button>
              </form>
              {!cryptoOk ? (
                <p className="text-xs text-amber-800">
                  WebCrypto is unavailable in this browser context — encrypted cache needs HTTPS
                  or localhost.
                </p>
              ) : null}
              <p className="text-[11px] text-slate-500">
                The passcode is not stored. If you forget it, clear the cached reports and open
                them again while the Hub is reachable. A weak passcode can be guessed offline.
              </p>
            </section>
          ) : null}

          {enabled && locked ? (
            <section className="space-y-2">
              <p className="text-slate-700">
                The encrypted cache is locked. Enter your passcode in the unlock prompt to open
                cached reports for this browser session; while locked, reports load from the Hub
                only.
              </p>
            </section>
          ) : null}

          {enabled && !locked ? (
            <section className="space-y-2">
              <p className="text-slate-700">
                Unlocked for this browser session. Cached reports are encrypted with AES-GCM
                (PBKDF2-SHA256); the passcode is not stored.
              </p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={lockNow}
                  className="min-h-11 rounded-xl border border-slate-300 px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50"
                >
                  Lock cache now
                </button>
                <button
                  type="button"
                  onClick={() => void removePasscode()}
                  disabled={busy}
                  className="min-h-11 rounded-xl border border-slate-300 px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
                >
                  {busy ? "Removing…" : "Remove passcode"}
                </button>
              </div>
              <p className="text-[11px] text-slate-500">
                Removing the passcode decrypts cached reports back to unencrypted browser
                storage.
              </p>
            </section>
          ) : null}

          <div aria-live="polite">
            {error ? (
              <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-xs text-red-800">
                {error}
              </p>
            ) : null}
            {message ? (
              <p className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs text-emerald-900">
                {message}
              </p>
            ) : null}
          </div>

          <section className="space-y-2 border-t border-slate-200 pt-4">
            <h3 className="text-sm font-bold text-slate-900">Auto-lock after inactivity</h3>
            <p className="text-xs text-slate-600">
              Optional. After the selected idle time without pointer, keyboard or touch
              activity, the offline cache key locks and the Hub browser session is signed
              out, showing the sign-in prompt. It warns 1 minute before locking and waits
              for an active voice recording or report generation to finish.
            </p>
            <label className="flex items-start gap-2 text-sm text-slate-800">
              <input
                type="checkbox"
                checked={idleSettings.enabled}
                onChange={(e) => updateIdle({ enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4"
              />
              <span className="font-semibold">Enable idle auto-lock</span>
            </label>
            <div>
              <label
                htmlFor="idle-lock-minutes"
                className="block text-xs font-semibold text-slate-700"
              >
                Auto-lock timeout
              </label>
              <select
                id="idle-lock-minutes"
                value={String(idleSettings.minutes)}
                onChange={(e) =>
                  updateIdle({ minutes: clampIdleMinutes(Number(e.target.value)) })
                }
                className="mt-1 min-h-11 w-full rounded-lg border border-slate-300 bg-white px-2 text-sm outline-none focus:border-slate-900"
              >
                {IDLE_LOCK_MINUTES_OPTIONS.map((minutes) => (
                  <option key={minutes} value={minutes}>
                    {minutes} minutes
                  </option>
                ))}
                {!(IDLE_LOCK_MINUTES_OPTIONS as readonly number[]).includes(
                  idleSettings.minutes,
                ) ? (
                  <option value={idleSettings.minutes}>{idleSettings.minutes} minutes</option>
                ) : null}
              </select>
            </div>
          </section>

          <section className="space-y-2 border-t border-slate-200 pt-4">
            <p className="text-slate-700">
              {cachedCount === 0
                ? "No cached reports are stored on this device."
                : `${cachedCount} cached report${cachedCount === 1 ? "" : "s"} stored on this device.`}
            </p>
            <button
              type="button"
              onClick={clear}
              className="min-h-11 rounded-xl border border-red-300 bg-white px-4 text-sm font-semibold text-red-800 hover:bg-red-50"
            >
              Clear cached reports
            </button>
          </section>
        </div>
      </aside>
    </>
  );
}
