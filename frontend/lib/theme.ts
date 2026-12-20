/**
 * Per-device theme preference (light / dark / follow system), localStorage.
 *
 * The preference is stored in localStorage (`healthvault-theme`) and resolved
 * to `light` or `dark`: `system` follows the OS via `prefers-color-scheme`.
 * The resolved theme is applied as `data-theme` on <html> (plus `colorScheme`),
 * which drives the dark palette in `app/globals.css` and the Mind Map /
 * Timeline chart colours. Only the web UI changes: generated offline HTML/PDF
 * and the printed wallet card stay black-on-white.
 */
export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "healthvault-theme";
export const THEME_EVENT = "healthvault-theme-changed";
export const THEME_OPTIONS: readonly ThemePreference[] = ["light", "dark", "system"];

const DARK_QUERY = "(prefers-color-scheme: dark)";

function normalizePreference(value: unknown): ThemePreference {
  return value === "light" || value === "dark" || value === "system" ? value : "system";
}

export function systemPrefersDark(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  try {
    return window.matchMedia(DARK_QUERY).matches;
  } catch {
    return false;
  }
}

export function resolveTheme(
  pref: ThemePreference,
  systemDark: boolean = systemPrefersDark(),
): ResolvedTheme {
  if (pref === "dark") return "dark";
  if (pref === "light") return "light";
  return systemDark ? "dark" : "light";
}

export function readThemePreference(): ThemePreference {
  if (typeof window === "undefined") return "system";
  try {
    return normalizePreference(window.localStorage.getItem(THEME_STORAGE_KEY));
  } catch {
    /* storage unavailable: follow the system */
    return "system";
  }
}

export function applyResolvedTheme(resolved: ResolvedTheme): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = resolved;
  root.style.colorScheme = resolved;
}

export function applyThemePreference(pref?: ThemePreference): ResolvedTheme {
  const resolved = resolveTheme(pref ?? readThemePreference());
  applyResolvedTheme(resolved);
  return resolved;
}

export function saveThemePreference(pref: ThemePreference): ThemePreference {
  const next = normalizePreference(pref);
  try {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(THEME_STORAGE_KEY, next);
    }
  } catch {
    /* storage unavailable: preference lasts for this page only */
  }
  const resolved = applyThemePreference(next);
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: resolved }));
  }
  return next;
}

export function currentResolvedTheme(): ResolvedTheme {
  if (typeof document !== "undefined") {
    const applied = document.documentElement.dataset.theme;
    if (applied === "dark" || applied === "light") return applied;
  }
  return resolveTheme(readThemePreference());
}

export function subscribeResolvedTheme(listener: (resolved: ResolvedTheme) => void): () => void {
  if (typeof window === "undefined") return () => {};
  let last = resolveTheme(readThemePreference());
  const emit = () => {
    const next = resolveTheme(readThemePreference());
    applyResolvedTheme(next);
    if (next !== last) {
      last = next;
      listener(next);
    }
  };
  let media: MediaQueryList | null = null;
  const onMediaChange = () => emit();
  try {
    media = window.matchMedia(DARK_QUERY);
    if (typeof media.addEventListener === "function") {
      media.addEventListener("change", onMediaChange);
    } else if (typeof media.addListener === "function") {
      media.addListener(onMediaChange);
    }
  } catch {
    media = null;
  }
  window.addEventListener(THEME_EVENT, emit);
  window.addEventListener("storage", emit);
  return () => {
    if (media) {
      if (typeof media.removeEventListener === "function") {
        media.removeEventListener("change", onMediaChange);
      } else if (typeof media.removeListener === "function") {
        media.removeListener(onMediaChange);
      }
    }
    window.removeEventListener(THEME_EVENT, emit);
    window.removeEventListener("storage", emit);
  };
}
