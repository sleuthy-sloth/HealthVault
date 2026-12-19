/**
 * Exam Room reading preferences (per device, localStorage).
 *
 * Text size is a five-step A− / A / A+ scale (90%..150%) and high contrast is
 * a boolean. These preferences affect only the web Exam Room view (report
 * article and advocacy scripts drawer); the generated offline HTML and PDF
 * are independent and stay unchanged.
 */
export const TEXT_SIZE_SCALES = [0.9, 1, 1.15, 1.3, 1.5] as const;
export const DEFAULT_TEXT_SIZE_INDEX = 1;
export const BASE_FONT_PX = 16;
export const TEXT_SIZE_STORAGE_KEY = "healthvault-exam-text-size";
export const HIGH_CONTRAST_STORAGE_KEY = "healthvault-exam-high-contrast";

export interface ReadingPrefs {
  textSizeIndex: number;
  highContrast: boolean;
}

function clampIndex(index: number): number {
  if (!Number.isFinite(index)) return DEFAULT_TEXT_SIZE_INDEX;
  return Math.max(0, Math.min(TEXT_SIZE_SCALES.length - 1, Math.trunc(index)));
}

export function readReadingPrefs(): ReadingPrefs {
  const prefs: ReadingPrefs = {
    textSizeIndex: DEFAULT_TEXT_SIZE_INDEX,
    highContrast: false,
  };
  if (typeof window === "undefined") return prefs;
  try {
    const rawIndex = window.localStorage.getItem(TEXT_SIZE_STORAGE_KEY);
    if (rawIndex !== null) {
      const parsed = Number.parseInt(rawIndex, 10);
      if (Number.isFinite(parsed)) prefs.textSizeIndex = clampIndex(parsed);
    }
    const rawContrast = window.localStorage.getItem(HIGH_CONTRAST_STORAGE_KEY);
    if (rawContrast === "true" || rawContrast === "1") prefs.highContrast = true;
  } catch {
    /* storage unavailable: keep defaults */
  }
  return prefs;
}

export function saveTextSizeIndex(index: number): number {
  const next = clampIndex(index);
  try {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(TEXT_SIZE_STORAGE_KEY, String(next));
    }
  } catch {
    /* storage unavailable: preference lasts for this page only */
  }
  return next;
}

export function saveHighContrast(enabled: boolean): void {
  try {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(
        HIGH_CONTRAST_STORAGE_KEY,
        enabled ? "true" : "false",
      );
    }
  } catch {
    /* storage unavailable: preference lasts for this page only */
  }
}

export function textSizePercent(index: number): number {
  return Math.round(TEXT_SIZE_SCALES[clampIndex(index)] * 100);
}

export function textSizePx(index: number): number {
  return Math.round(BASE_FONT_PX * TEXT_SIZE_SCALES[clampIndex(index)]);
}
