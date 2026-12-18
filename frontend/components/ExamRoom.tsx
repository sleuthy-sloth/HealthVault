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
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import SafeMarkdown from "@/components/SafeMarkdown";
import { apiBlobUrl, apiGet, errorMessage } from "@/lib/api";
import type { ReportContent } from "@/lib/types";

interface CachedReport {
  path: string;
  content: ReportContent;
  cachedAt: string; // ISO timestamp of the successful load
  generated: string | null; // report's own generated timestamp, if in meta
  provider: string | null;
  title: string | null;
}

const CACHE_PREFIX = "healthvault-exam-report:";
const LAST_CACHE_KEY = "healthvault-exam-report:last";

function metaString(meta: Record<string, unknown>, key: string): string | null {
  const value = meta?.[key];
  return typeof value === "string" && value.trim() ? value : null;
}

function cacheReport(path: string, content: ReportContent): CachedReport {
  const entry: CachedReport = {
    path,
    content,
    cachedAt: new Date().toISOString(),
    generated: metaString(content.meta, "generated"),
    provider: metaString(content.meta, "provider"),
    title: metaString(content.meta, "title"),
  };
  try {
    window.localStorage.setItem(CACHE_PREFIX + path, JSON.stringify(entry));
    window.localStorage.setItem(LAST_CACHE_KEY, JSON.stringify(entry));
  } catch {
    /* storage full/unavailable: offline copy just won't exist */
  }
  return entry;
}

function readCache(path: string): CachedReport | null {
  try {
    const raw =
      (path ? window.localStorage.getItem(CACHE_PREFIX + path) : null) ??
      window.localStorage.getItem(LAST_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as CachedReport;
    if (!parsed || typeof parsed.cachedAt !== "string" || !parsed.content?.markdown) return null;
    return parsed;
  } catch {
    return null;
  }
}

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

  const load = useCallback(async () => {
    if (!path) {
      const last = readCache("");
      if (last) {
        setContent(last.content);
        setCached(last);
        setFromCache(true);
        setError(null);
      } else {
        setError("No report selected. Go to Reports and tap Exam Room on a report.");
      }
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const fresh = await apiGet<ReportContent>(
        `/api/reports/content?path=${encodeURIComponent(path)}`,
      );
      setContent(fresh);
      setCached(cacheReport(path, fresh));
      setFromCache(false);
    } catch (err) {
      const fallback = readCache(path);
      if (fallback) {
        setContent(fallback.content);
        setCached(fallback);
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
    }
  }, [path]);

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
      // Fetch with the token header; a plain <a href> cannot attach it.
      const url = await apiBlobUrl(pdfPath);
      window.open(url, "_blank", "noreferrer");
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const reportLabel = [cached?.provider, cached?.title].filter(Boolean).join(" — ");

  return (
    <div className="space-y-4">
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
              No cached copy of this report is on this device yet. Open it once while the Hub is
              reachable and it will be kept here for offline use.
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
              Cached on this device {fmtDateTime(cached.cachedAt)} for offline use.
            </p>
          ) : null}
          <article className="prose-report mx-auto max-w-3xl rounded-2xl border border-slate-300 bg-white p-5 sm:p-8">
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
              className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-slate-300 bg-white shadow-2xl"
            >
              <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
                <h2 className="text-base font-bold">Advocacy &amp; Charting Scripts</h2>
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
              <div className="prose-report flex-1 space-y-4 overflow-y-auto p-4 text-[15px] leading-relaxed">
                {snippets.script ? (
                  <section>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">Read this aloud</h3>
                    <div className="mt-1.5 rounded-xl border border-slate-900 bg-slate-50 p-3">
                      <SafeMarkdown>{snippets.script}</SafeMarkdown>
                    </div>
                  </section>
                ) : null}
                {snippets.questions ? (
                  <section>
                    <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">Questions</h3>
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
    </div>
  );
}
