"use client";

/**
 * Per-device theme toggle in the header (light / dark / follow system).
 *
 * The choice is saved in localStorage via `lib/theme.ts`, applied to the
 * document (`data-theme`), and kept in sync across tabs and with the OS
 * `prefers-color-scheme` when set to System.
 */
import { useEffect, useState } from "react";
import {
  THEME_EVENT,
  THEME_OPTIONS,
  readThemePreference,
  saveThemePreference,
  type ThemePreference,
} from "@/lib/theme";

const LABELS: Record<ThemePreference, string> = {
  light: "Light",
  dark: "Dark",
  system: "System",
};

export default function ThemeToggle() {
  const [preference, setPreference] = useState<ThemePreference>("system");

  useEffect(() => {
    setPreference(readThemePreference());
    const sync = () => setPreference(readThemePreference());
    window.addEventListener(THEME_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(THEME_EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  return (
    <select
      id="theme-select"
      aria-label="Theme"
      value={preference}
      onChange={(e) => setPreference(saveThemePreference(e.target.value as ThemePreference))}
      className="min-h-11 rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-800 outline-none focus:border-slate-900"
    >
      {THEME_OPTIONS.map((option) => (
        <option key={option} value={option}>
          {LABELS[option]}
        </option>
      ))}
    </select>
  );
}
