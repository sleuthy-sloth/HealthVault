"use client";

/**
 * Global idle auto-lock manager (mounted in the layout).
 *
 * When enabled in the cache settings drawer, idle time without pointer,
 * keyboard or touch activity triggers a one-minute warning and then locks the
 * offline cache key, calls the Hub logout endpoint to clear the browser
 * session, and reloads to show the sign-in prompt. Activity resets the timer.
 * While a voice recording or report generation is active the lock is deferred
 * until it finishes.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { apiSignOut } from "@/lib/api";
import { lockCacheNow } from "@/lib/offlineCache";
import {
  DEFAULT_IDLE_LOCK_MINUTES,
  IDLE_LOCK_EVENT,
  isIdleInhibited,
  readIdleLockSettings,
  subscribeIdleInhibit,
  type IdleLockSettings,
} from "@/lib/idleLock";

const ACTIVITY_EVENTS = ["pointerdown", "pointermove", "keydown", "touchstart"] as const;

export default function IdleLockManager() {
  const [settings, setSettings] = useState<IdleLockSettings>({
    enabled: false,
    minutes: DEFAULT_IDLE_LOCK_MINUTES,
  });
  const [warningVisible, setWarningVisible] = useState(false);

  const settingsRef = useRef<IdleLockSettings>(settings);
  settingsRef.current = settings;
  const warnTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lockTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pendingRef = useRef(false);
  const lockingRef = useRef(false);
  const lastPointerMoveRef = useRef(0);

  const clearTimers = useCallback(() => {
    if (warnTimerRef.current !== null) {
      clearTimeout(warnTimerRef.current);
      warnTimerRef.current = null;
    }
    if (lockTimerRef.current !== null) {
      clearTimeout(lockTimerRef.current);
      lockTimerRef.current = null;
    }
  }, []);

  const performLock = useCallback(() => {
    if (lockingRef.current) return;
    lockingRef.current = true;
    clearTimers();
    pendingRef.current = false;
    setWarningVisible(false);
    lockCacheNow();
    apiSignOut()
      .catch(() => undefined)
      .finally(() => {
        window.location.reload();
      });
  }, [clearTimers]);

  const schedule = useCallback(() => {
    clearTimers();
    pendingRef.current = false;
    setWarningVisible(false);
    const current = settingsRef.current;
    if (!current.enabled) return;
    const totalMs = current.minutes * 60 * 1000;
    const warnAt = Math.max(0, totalMs - 60_000);
    if (warnAt > 0) {
      warnTimerRef.current = setTimeout(() => {
        setWarningVisible(true);
      }, warnAt);
    } else {
      setWarningVisible(true);
    }
    lockTimerRef.current = setTimeout(() => {
      if (isIdleInhibited()) {
        pendingRef.current = true;
        return;
      }
      performLock();
    }, totalMs);
  }, [clearTimers, performLock]);

  const onActivity = useCallback(
    (event: Event) => {
      if (event.type === "pointermove") {
        const now = Date.now();
        if (now - lastPointerMoveRef.current < 1000) return;
        lastPointerMoveRef.current = now;
      }
      if (!settingsRef.current.enabled || lockingRef.current) return;
      schedule();
    },
    [schedule],
  );

  // Load persisted settings on mount.
  useEffect(() => {
    const loaded = readIdleLockSettings();
    settingsRef.current = loaded;
    setSettings(loaded);
  }, []);

  // Live updates from the cache settings drawer (or another tab).
  useEffect(() => {
    const onSettingsChanged = () => {
      const loaded = readIdleLockSettings();
      settingsRef.current = loaded;
      setSettings(loaded);
      if (!lockingRef.current) schedule();
    };
    window.addEventListener(IDLE_LOCK_EVENT, onSettingsChanged);
    window.addEventListener("storage", onSettingsChanged);
    return () => {
      window.removeEventListener(IDLE_LOCK_EVENT, onSettingsChanged);
      window.removeEventListener("storage", onSettingsChanged);
    };
  }, [schedule]);

  // Arm the idle timer and activity listeners while enabled.
  useEffect(() => {
    if (!settings.enabled) {
      clearTimers();
      pendingRef.current = false;
      setWarningVisible(false);
      return;
    }
    schedule();
    for (const eventName of ACTIVITY_EVENTS) {
      window.addEventListener(eventName, onActivity, { passive: true });
    }
    return () => {
      for (const eventName of ACTIVITY_EVENTS) {
        window.removeEventListener(eventName, onActivity);
      }
      clearTimers();
    };
  }, [settings.enabled, settings.minutes, schedule, onActivity, clearTimers]);

  // If the timer fired during a voice recording or report generation, lock
  // as soon as the last inhibitor finishes.
  useEffect(() => {
    return subscribeIdleInhibit(() => {
      if (pendingRef.current && !isIdleInhibited() && !lockingRef.current) {
        performLock();
      }
    });
  }, [performLock]);

  if (!warningVisible) return null;

  return (
    <div
      role="alert"
      className="print:hidden fixed inset-x-0 bottom-4 z-50 mx-auto flex max-w-lg flex-wrap items-center gap-3 rounded-2xl border-2 border-black bg-white px-4 py-3 text-sm text-slate-900 shadow-2xl"
    >
      <p className="min-w-0 flex-1 font-semibold">
        Auto-lock in 1 minute — tap or type to stay signed in.
      </p>
      <button
        type="button"
        onClick={() => schedule()}
        className="inline-flex min-h-11 shrink-0 items-center rounded-xl border border-black bg-white px-4 text-sm font-semibold text-slate-900 hover:bg-slate-100"
      >
        Stay signed in
      </button>
    </div>
  );
}
