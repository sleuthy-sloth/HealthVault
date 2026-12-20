/**
 * Optional idle auto-lock settings and inhibition registry (per device).
 *
 * Settings live in localStorage (`healthvault-idle-lock`) and are configured
 * from the cache settings drawer. Components that must not be interrupted
 * (active voice recording, report generation) call beginIdleInhibit() and
 * endIdleInhibit() so the IdleLockManager defers locking until they finish.
 */
export interface IdleLockSettings {
  enabled: boolean;
  minutes: number;
}

export const IDLE_LOCK_STORAGE_KEY = "healthvault-idle-lock";
export const IDLE_LOCK_EVENT = "healthvault-idle-lock-changed";
export const IDLE_LOCK_MINUTES_OPTIONS = [2, 5, 10, 15, 30, 60] as const;
export const DEFAULT_IDLE_LOCK_MINUTES = 5;
export const MIN_IDLE_LOCK_MINUTES = 2;
export const MAX_IDLE_LOCK_MINUTES = 120;

export function clampIdleMinutes(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_IDLE_LOCK_MINUTES;
  return Math.min(
    MAX_IDLE_LOCK_MINUTES,
    Math.max(MIN_IDLE_LOCK_MINUTES, Math.round(value)),
  );
}

export function readIdleLockSettings(): IdleLockSettings {
  const defaults: IdleLockSettings = {
    enabled: false,
    minutes: DEFAULT_IDLE_LOCK_MINUTES,
  };
  if (typeof window === "undefined") return defaults;
  try {
    const raw = window.localStorage.getItem(IDLE_LOCK_STORAGE_KEY);
    if (!raw) return defaults;
    const parsed = JSON.parse(raw) as Partial<IdleLockSettings> | null;
    if (!parsed || typeof parsed !== "object") return defaults;
    return {
      enabled: parsed.enabled === true,
      minutes: clampIdleMinutes(Number(parsed.minutes)),
    };
  } catch {
    return defaults;
  }
}

export function saveIdleLockSettings(settings: IdleLockSettings): IdleLockSettings {
  const next: IdleLockSettings = {
    enabled: Boolean(settings.enabled),
    minutes: clampIdleMinutes(Number(settings.minutes)),
  };
  try {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(IDLE_LOCK_STORAGE_KEY, JSON.stringify(next));
    }
  } catch {
    /* storage unavailable: setting lasts for this page only */
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event(IDLE_LOCK_EVENT));
  }
  return next;
}

let inhibitCount = 0;
const inhibitListeners = new Set<() => void>();

export function beginIdleInhibit(): void {
  inhibitCount += 1;
}

export function endIdleInhibit(): void {
  if (inhibitCount > 0) inhibitCount -= 1;
  if (inhibitCount === 0) {
    for (const listener of Array.from(inhibitListeners)) {
      try {
        listener();
      } catch {
        /* listener errors must not break the recorder / report flow */
      }
    }
  }
}

export function isIdleInhibited(): boolean {
  return inhibitCount > 0;
}

export function subscribeIdleInhibit(listener: () => void): () => void {
  inhibitListeners.add(listener);
  return () => {
    inhibitListeners.delete(listener);
  };
}
