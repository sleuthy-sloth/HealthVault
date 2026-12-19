"use client";

/**
 * Exam Room Mode with an offline copy.
 *
 * Every report that loads successfully is cached in this browser's
 * localStorage (per report path, plus a pointer to the most recent one).
 * If the Hub can't be reached — clinic Wi-Fi, Tailscale down, laptop asleep
 * — the cached copy renders instead, under a clear banner naming when it
 * was cached. The Markdown (including the advocacy scripts) is what is
 * cached; the PDF is not, so "Open PDF" is unavailable offline.
 *
 * Optional passcode lock: when enabled, cached reports are encrypted with
 * WebCrypto AES-GCM (PBKDF2-SHA256 key derivation). A full page load
 * starts locked and prompts to unlock; while locked the report falls back
 * to the Hub, and cached reports are only opened after unlocking. The
 * cache state (locked / unlocked / unencrypted) is shown in the toolbar,
 * and the cache settings drawer can set/remove a passcode or clear the
 * cached reports.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import SafeMarkdown from "@/components/SafeMarkdown";
import OfflineCachePanel from "@/components/OfflineCachePanel";
import ReadingControls from "@/components/ReadingControls";
import { apiBlobUrl, apiGet, errorMessage } from "@/lib/api";
import {
  DEFAULT_TEXT_SIZE_INDEX,
  readReadingPrefs,
  saveHighContrast,
  saveTextSizeIndex,
  textSizePx,
} from "@/lib/readingPrefs";
import {
  buildCachedEntry,
  clearCachedReports,
  countCachedReports,
  hasUnlockedCacheKey,
  isCacheLockEnabled,
  lockCacheNow,
  readCachedReport,
  removeCachePasscode,
  setCachePasscode,
  storeCachedReport,
  unlockCache,
  webCryptoAvailable,
  type CachedReport,
} from "@/lib/offlineCache";
import type { ReportContent } from "@/lib/types";

function fmtDateTime(iso: string | null): string {
  if (!iso) return "unknown date";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

export default function ExamRoom() {
  const params = useSearchParams();
  const path = params.get("path") ?? "";
  const [content, setContent] = useState<ReportContent | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cached, setCached] = useState<CachedReport | null>(null);
  const [fromCache, setFromCache] = useState(false);
  const [showScripts, setShowScripts] = useState(false);
  const scriptsCloseRef = useRef<HTMLButtonElement | null>(null);
  const scriptsToggleRef = useRef<HTMLButtonElement | null>(null);

  const [cacheEnabled, setCacheEnabled] = useState(false);
  const [cacheLocked, setCacheLocked] = useState(false);
  const [cachedCount, setCachedCount] = useState(0);
  const [cacheNotice, setCacheNotice] = useState<string | null>(null);
  const [showCachePanel, setShowCachePanel] = useState(false);
  const [unlockValue, setUnlockValue] = useState("");
  const [unlockError, setUnlockError] = useState<string | null>(null);
  const [unlocking, setUnlocking] = useState(false);
  const [textSizeIndex, setTextSizeIndex] = useState(DEFAULT_TEXT_SIZE_INDEX);
  const [highContrast, setHighContrast] = useState(false);

  useEffect(() => {
    const prefs = readReadingPrefs();
    setTextSizeIndex(prefs.textSizeIndex);
    setHighContrast(prefs.highContrast);
  }, []);

  const changeTextSize = (index: number) => {
    setTextSizeIndex(saveTextSizeIndex(index));
  };

  const toggleHighContrast = () => {
    const next = !highContrast;
    setHighContrast(next);
    saveHighContrast(next);
  };

  const refreshCacheState = useCallback(() => {
    const enabled = isCacheLockEnabled();
    setCacheEnabled(enabled);
    setCacheLocked(enabled && !hasUnlockedCacheKey());
    setCachedCount(countCachedReports());
  }, []);

  const load = useCallback(async () => {
    refreshCacheState();
    if (!path) {
      const result = await readCachedReport("");
      if (result.entry) {
        setContent(result.entry.content);
        setCached(result.entry);
        setFromCache(true);
        setError(null);
      } else {
        setContent(null);
        setCached(null);
        setFromCache(false);
        setError("No report selected. Go to Reports and tap Exam Room on a report.");
      }
      setLoading(false);
      refreshCacheState();
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const fresh = await apiGet<ReportContent>(
        `/api/reports/content?path=${encodeURIComponent(path)}`,
      );
      setContent(fresh);
      setFromCache(false);
      if (!isCacheLockEnabled()) {
        const entry = buildCachedEntry(path, fresh);
        setCached((await storeCachedReport(entry)) ? entry : null);
      } else if (hasUnlockedCacheKey()) {
        const entry = buildCachedEntry(path, fresh);
        setCached((await storeCachedReport(entry)) ? entry : null);
      } else {
        // Locked: the report came from the Hub; never write plaintext.
        setCached(null);
      }
    } catch (err) {
      const fallback = await readCachedReport(path);
      if (fallback.entry) {
        setContent(fallback.entry.content);
        setCached(fallback.entry);
        setFromCache(true);
        setError(errorMessage(err));
      } else {
        setContent(null);
        setCached(null);
        setFromCache(false);
        setError(errorMessage(err));
      }
    } finally {
      setLoading(false);
      refreshCacheState();
    }
  }, [path, refreshCacheState]);

  useEffect(() => {
    void load();
  }, [load]);

  // Focus the scripts panel's Close button when it opens; Esc closes and
  // focus returns to the toggle.
  useEffect(() => {
    if (!showScripts) return;
    scriptsCloseRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setShowScripts(false);
        scriptsToggleRef.current?.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [showScripts]);

  const unlock = async () => {
    if (!unlockValue) {
      setUnlockError("Enter your cache passcode.");
      return;
    }
    setUnlocking(true);
    setUnlockError(null);
    try {
      await unlockCache(unlockValue);
      setUnlockValue("");
      setCacheLocked(false);
      setCachedCount(countCachedReports());
      if (!content) {
        const result = await readCachedReport(path);
        if (result.entry) {
          setContent(result.entry.content);
          setCached(result.entry);
          setFromCache(true);
          setError(null);
          setCacheNotice("Cache unlocked — showing the cached report.");
        } else {
          setCacheNotice("Cache unlocked, but no cached report is stored for this report yet.");
        }
      } else if (!fromCache) {
        const entry = buildCachedEntry(path, content);
        if (await storeCachedReport(entry)) setCached(entry);
        setCacheNotice("Cache unlocked.");
      } else {
        setCacheNotice("Cache unlocked.");
      }
    } catch (err) {
      setUnlockError(errorMessage(err));
    } finally {
      setUnlocking(false);
    }
  };

  const handleSetPasscode = async (passcode: string) => {
    await setCachePasscode(passcode);
    setCacheEnabled(true);
    setCacheLocked(false);
    setCachedCount(countCachedReports());
    if (content && !fromCache && path) {
      const entry = buildCachedEntry(path, content);
      if (await storeCachedReport(entry)) setCached(entry);
    }
    setCacheNotice("Cache locked with a passcode (encrypted).");
  };

  const handleLockNow = () => {
    lockCacheNow();
    setCacheLocked(true);
    if (fromCache) {
      setContent(null);
      setCached(null);
      setFromCache(false);
      setError(null);
    }
    setCacheNotice("Offline cache locked.");
  };

  const handleRemovePasscode = async () => {
    const n = await removeCachePasscode();
    setCacheEnabled(false);
    setCacheLocked(false);
    setCachedCount(countCachedReports());
    setCacheNotice(
      n > 0
        ? `Passcode removed — ${n} cached report${n === 1 ? "" : "s"} are unencrypted again.`
        : "Passcode removed.",
    );
  };

  const handleClearCached = () => {
    const n = clearCachedReports();
    setCachedCount(countCachedReports());
    if (fromCache) {
      setCached(null);
      setFromCache(false);
    }
    setCacheNotice(
      n > 0
        ? `Cleared ${n} cached report${n === 1 ? "" : "s"}.`
        : "No cached reports to clear.",
    );
    return n;
  };

  const snippets = useMemo(() => {
    if (!content) return { questions: "", script: "" };
    const q = content.markdown.match(/## Questions to consider asking\s*\n([\s\S]*?)(?=\n## |$)/);
    const s = content.markdown.match(/## Advocacy & charting script\s*\n([\s\S]*?)(?=\n## |$)/);
    return { questions: q ? q[1].trim() : "", script: s ? s[1].trim() : "" };
  }, [content]);

  const pdfPath =
    content?.pdf_path && !fromCache
      ? `/api/reports/pdf?path=${encodeURIComponent(content.pdf_path)}`
      : null;

  const openPdf = async () => {
    if (!pdfPath) return;
    try {
      // Fetch with the session cookie; a plain <a href> cannot attach headers.
      const url = await apiBlobUrl(pdfPath);
      window.open(url, "_blank", "noreferrer");
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const htmlPath =
    content?.html_path && !fromCache
      ? `/api/reports/html?path=${encodeURIComponent(content.html_path)}`
      : null;

  const openHtml = async () => {
    if (!htmlPath) return;
    try {
      // Self-contained offline HTML (inline CSS, no network). The same file is
      // saved in 06_Reports/ so the iPad can open it from Files/Obsidian with
      // no Hub at all — Obsidian Sync delivers it before the appointment.
      const url = await apiBlobUrl(htmlPath);
      window.open(url, "_blank", "noreferrer");
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const reportLabel = [cached?.provider, cached?.title].filter(Boolean).join(" — ");
  const cryptoOk = webCryptoAvailable();
  const fontPx = textSizePx(textSizeIndex);

  return (
    <div className={`space-y-4${highContrast ? " exam-high-contrast" : ""}`}>
      <div className="flex flex-wrap items-center gap-2">
        <Link
          href="/reports"
          className="inline-flex min-h-11 items-center rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50"
        >
          ← Reports
        </Link>
        <h1 className="mr-auto text-xl font-bold tracking-tight">Exam Room Mode</h1>
        {pdfPath ? (
          <button
            type="button"
            onClick={() => void openPdf()}
            className="inline-flex min-h-11 items-center rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50"
          >
            Open PDF
          </button>
        ) : null}
        {htmlPath ? (
          <button
            type="button"
            onClick={() => void openHtml()}
            className="inline-flex min-h-11 items-center rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50"
          >
            Open offline HTML
          </button>
        ) : null}
        <ReadingControls
          textSizeIndex={textSizeIndex}
          highContrast={highContrast}
          onChangeTextSize={changeTextSize}
          onToggleHighContrast={toggleHighContrast}
        />
        <button
          type="button"
          aria-label={
            !cacheEnabled
              ? "Offline cache unencrypted. Open cache settings"
              : cacheLocked
                ? "Offline cache locked. Open cache settings"
                : "Offline cache unlocked. Open cache settings"
          }
          aria-expanded={showCachePanel}
          onClick={() => setShowCachePanel(true)}
          className={`min-h-11 rounded-xl border px-4 text-sm font-semibold ${
            !cacheEnabled
              ? "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"
              : cacheLocked
                ? "border-amber-400 bg-amber-50 text-amber-900 hover:bg-amber-100"
                : "border-emerald-300 bg-emerald-50 text-emerald-900 hover:bg-emerald-100"
          }`}
        >
          {!cacheEnabled ? "Cache unencrypted" : cacheLocked ? "Cache locked" : "Cache unlocked"}
        </button>
        <button
          type="button"
          ref={scriptsToggleRef}
          onClick={() => setShowScripts((v) => !v)}
          disabled={!content}
          aria-expanded={showScripts}
          className="min-h-11 rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {showScripts ? "Hide scripts" : "Advocacy & Charting Scripts"}
        </button>
      </div>

      <div aria-live="polite">
        {cacheNotice ? (
          <p className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700">
            {cacheNotice}
          </p>
        ) : null}
      </div>

      {cacheEnabled && cacheLocked ? (
        <section
          aria-label="Unlock offline cache"
          className="rounded-2xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
        >
          <p className="font-semibold">Offline cache locked</p>
          <p className="mt-1 text-xs text-amber-900">
            {cachedCount > 0
              ? "The cached report on this device is encrypted. Enter your passcode to unlock the cache for this browser session; if the Hub is reachable, the report loads from the Hub."
              : "The offline cache is locked. Enter your passcode to unlock it for this browser session."}
          </p>
          <form
            className="mt-2 flex flex-wrap items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void unlock();
            }}
          >
            <div className="min-w-[10rem] flex-1">
              <label
                htmlFor="cache-unlock-passcode"
                className="block text-xs font-semibold text-amber-900"
              >
                Cache passcode
              </label>
              <input
                id="cache-unlock-passcode"
                type="password"
                value={unlockValue}
                onChange={(e) => setUnlockValue(e.target.value)}
                autoComplete="off"
                className="mt-1 w-full rounded-lg border border-amber-400 bg-white px-2 py-1.5 text-sm outline-none focus:border-amber-700"
              />
            </div>
            <button
              type="submit"
              disabled={unlocking}
              className="min-h-11 rounded-xl bg-amber-900 px-4 text-sm font-semibold text-white hover:bg-amber-800 disabled:opacity-50"
            >
              {unlocking ? "Unlocking…" : "Unlock cache"}
            </button>
          </form>
          {unlockError ? (
            <p role="alert" className="mt-2 text-xs text-red-700">
              {unlockError}
            </p>
          ) : null}
          {!cryptoOk ? (
            <p className="mt-2 text-xs text-amber-900">
              WebCrypto is unavailable in this browser context — open the UI over HTTPS or
              localhost to unlock.
            </p>
          ) : null}
        </section>
      ) : null}

      <div aria-live="polite">
        {loading ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
            Loading report…
          </div>
        ) : null}

        {fromCache && cached ? (
          <div className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
            <p className="font-semibold">
              Offline — showing report cached {fmtDateTime(cached.cachedAt)}
              {reportLabel ? ` (${reportLabel})` : ""}
              {cached.path !== path && path
                ? ". This is the most recent report cached on this device, not the one in the link."
                : "."}
            </p>
            {cached.generated ? (
              <p className="mt-1">Report generated {fmtDateTime(cached.generated)}.</p>
            ) : null}
            <p className="mt-1">
              The PDF isn&apos;t stored on this device, so it can&apos;t open offline. The report
              text and scripts below are the cached copy.
            </p>
            {error ? <p className="mt-1 text-xs text-amber-800">{error}</p> : null}
            <button
              type="button"
              onClick={() => void load()}
              className="mt-2 min-h-11 rounded-xl border border-amber-400 bg-white px-4 text-sm font-semibold text-amber-900 hover:bg-amber-100"
            >
              Try reconnecting
            </button>
          </div>
        ) : error && !content ? (
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
            <p>{error}</p>
            <p className="mt-1">
              {cacheEnabled && cacheLocked
                ? "The Hub is unreachable and the offline cache is locked. Enter your passcode above to open the cached report."
                : "No cached copy of this report is on this device yet. Open it once while the Hub is reachable and it will be kept here for offline use."}
            </p>
          </div>
        ) : error && content ? (
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">{error}</div>
        ) : null}
      </div>

      {content ? (
        <>
          {!fromCache && cached ? (
            <p className="text-xs text-slate-500">
              {reportLabel ? `${reportLabel} · ` : ""}
              {cached.generated ? `Generated ${fmtDateTime(cached.generated)} · ` : ""}
              Cached on this device {fmtDateTime(cached.cachedAt)} for offline use
              {cacheEnabled ? " (encrypted)" : ""}.
            </p>
          ) : null}
          <article
            className="prose-report mx-auto max-w-3xl rounded-2xl border border-slate-300 bg-white p-5 sm:p-8"
            style={{ fontSize: `${fontPx}px` }}
          >
            <SafeMarkdown>{content.markdown}</SafeMarkdown>
            {!content.markdown.toLowerCase().includes("not a medical diagnosis") ? (
              <p className="mt-4 border-t border-slate-200 pt-3 text-xs text-slate-500">
                Patient-Reported Symptom Summary &amp; Clinical Terminology Reference — not a medical diagnosis.
              </p>
            ) : null}
          </article>

          {showScripts ? (
            <aside
              role="dialog"
              aria-modal="true"
              aria-label="Advocacy and charting scripts"
              className="exam-scripts-drawer fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-slate-300 bg-white shadow-2xl"
              style={{ fontSize: `${fontPx}px` }}
            >
              <div className="exam-scripts-header flex items-center justify-between border-b border-slate-200 px-4 py-3">
                <h2 className="text-[1.1em] font-bold">Advocacy &amp; Charting Scripts</h2>
                <button
                  type="button"
                  ref={scriptsCloseRef}
                  onClick={() => {
                    setShowScripts(false);
                    scriptsToggleRef.current?.focus();
                  }}
                  className="min-h-10 rounded-lg border border-slate-300 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Close
                </button>
              </div>
              <div className="prose-report flex-1 space-y-4 overflow-y-auto p-4 leading-relaxed">
                {snippets.script ? (
                  <section>
                    <h3 className="text-[0.8em] font-bold uppercase tracking-wider text-slate-500">Read this aloud</h3>
                    <div className="exam-script-box mt-1.5 rounded-xl border p-3">
                      <SafeMarkdown>{snippets.script}</SafeMarkdown>
                    </div>
                  </section>
                ) : null}
                {snippets.questions ? (
                  <section>
                    <h3 className="text-[0.8em] font-bold uppercase tracking-wider text-slate-500">Questions</h3>
                    <SafeMarkdown>{snippets.questions}</SafeMarkdown>
                  </section>
                ) : null}
                {!snippets.script && !snippets.questions ? (
                  <p className="text-sm text-slate-600">This report has no script section.</p>
                ) : null}
              </div>
            </aside>
          ) : null}
        </>
      ) : null}

      {showCachePanel ? (
        <OfflineCachePanel
          enabled={cacheEnabled}
          locked={cacheLocked}
          cachedCount={cachedCount}
          onClose={() => setShowCachePanel(false)}
          onSetPasscode={handleSetPasscode}
          onLockNow={handleLockNow}
          onRemovePasscode={handleRemovePasscode}
          onClearCached={handleClearCached}
        />
      ) : null}
    </div>
  );
}
