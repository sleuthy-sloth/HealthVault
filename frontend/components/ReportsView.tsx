"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { apiGet, apiPost, apiText, errorMessage } from "@/lib/api";
import { beginIdleInhibit, endIdleInhibit } from "@/lib/idleLock";
import type { CalendarImportResult, GeneratedReport, Provider, ReportSummary } from "@/lib/types";

function describeImport(res: CalendarImportResult): string {
  const parts = [
    `Imported ${res.events} calendar event${res.events === 1 ? "" : "s"}`,
    `updated ${res.providers_updated} provider${res.providers_updated === 1 ? "" : "s"}`,
  ];
  if (res.skipped_ambiguous) {
    parts.push(
      `${res.skipped_ambiguous} ambiguous event${res.skipped_ambiguous === 1 ? "" : "s"} skipped`,
    );
  }
  return parts.join("; ") + ".";
}

function fmtDate(value: string | null | undefined): string {
  if (!value) return "—";
  return value.slice(0, 10);
}

export default function ReportsView() {
  const [providers, setProviders] = useState<Provider[]>([]);
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [lastResult, setLastResult] = useState<GeneratedReport | null>(null);
  const [embedImages, setEmbedImages] = useState(true);
  const [calendarBusy, setCalendarBusy] = useState<"caldav" | "ics" | null>(null);
  const [exportBusy, setExportBusy] = useState(false);
  const [calendarNotice, setCalendarNotice] = useState<string | null>(null);
  const icsInputRef = useRef<HTMLInputElement | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [p, r] = await Promise.all([
        apiGet<{ providers: Provider[] }>("/api/providers"),
        apiGet<{ reports: ReportSummary[] }>("/api/reports"),
      ]);
      setProviders(p.providers);
      setReports(r.reports);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Idle auto-lock must not interrupt an active report generation.
  useEffect(() => {
    if (busyId === null) return;
    beginIdleInhibit();
    return () => endIdleInhibit();
  }, [busyId]);

  const generate = async (provider: Provider) => {
    setBusyId(provider.id);
    setError(null);
    setLastResult(null);
    try {
      const result = await apiPost<GeneratedReport>(
        `/api/reports/generate/${encodeURIComponent(provider.id)}`,
        { embed_images: embedImages },
      );
      setLastResult(result);
      const r = await apiGet<{ reports: ReportSummary[] }>("/api/reports");
      setReports(r.reports);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const importCalDav = async () => {
    setCalendarBusy("caldav");
    setError(null);
    setCalendarNotice(null);
    try {
      const result = await apiPost<CalendarImportResult>("/api/calendar/caldav/import", {});
      setCalendarNotice(describeImport(result));
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCalendarBusy(null);
    }
  };

  const exportVisits = async () => {
    setExportBusy(true);
    setError(null);
    setCalendarNotice(null);
    try {
      const ics = await apiText("/api/calendar/export/visits.ics");
      const count = (ics.match(/BEGIN:VEVENT/g) || []).length;
      const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "healthvault-visits.ics";
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 5000);
      setCalendarNotice(
        count > 0
          ? `Exported ${count} visit date${count === 1 ? "" : "s"} to healthvault-visits.ics.`
          : "Exported healthvault-visits.ics (no provider visit dates found).",
      );
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setExportBusy(false);
    }
  };

  const importIcs = async () => {
    const file = icsInputRef.current?.files && icsInputRef.current.files[0];
    if (!file) {
      setError("Choose an .ics file exported from your calendar first.");
      return;
    }
    setCalendarBusy("ics");
    setError(null);
    setCalendarNotice(null);
    try {
      const ics = await file.text();
      const result = await apiPost<CalendarImportResult>("/api/calendar/import", { ics });
      setCalendarNotice(describeImport(result));
      if (icsInputRef.current) icsInputRef.current.value = "";
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setCalendarBusy(null);
    }
  };

  return (
    <div className="space-y-5">
      <div aria-live="polite" className="space-y-2">
        {error ? (
          <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>
        ) : null}
        {calendarNotice ? (
          <p className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900">
            {calendarNotice}
          </p>
        ) : null}
        {busyId ? <p className="text-sm text-slate-600">Generating report…</p> : null}
        {calendarBusy ? (
          <p className="text-sm text-slate-600">
            {calendarBusy === "caldav" ? "Importing from calendar…" : "Importing ICS file…"}
          </p>
        ) : null}
        {exportBusy ? <p className="text-sm text-slate-600">Preparing visits .ics…</p> : null}
      </div>

      {lastResult ? (
        <div aria-live="polite" className="rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
          <p className="font-semibold">Report ready for {lastResult.provider.name}</p>
          <p className="mt-1 text-xs">
            Saved to {lastResult.markdown_path}
            {lastResult.pdf_path ? `, ${lastResult.pdf_path}` : " (PDF not generated)"}
            {lastResult.html_path
              ? `, and ${lastResult.html_path} (offline HTML)`
              : " (offline HTML not generated)"}
          </p>
          {typeof lastResult.embedded_images === "number" && lastResult.embedded_images > 0 ? (
            <p className="mt-1 text-xs">
              Embedded {lastResult.embedded_images} photo
              {lastResult.embedded_images === 1 ? "" : "s"} in the PDF and offline HTML.
            </p>
          ) : null}
          {lastResult.skipped_images && lastResult.skipped_images.length > 0 ? (
            <div className="mt-1 text-xs text-amber-900">
              <p>Not embedded:</p>
              <ul className="list-disc pl-5">
                {lastResult.skipped_images.map((s, i) => (
                  <li key={`${s.filename ?? "photo"}-${i}`}>
                    {s.filename ?? "photo"} — {s.reason}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {lastResult.warning ? <p className="mt-1 text-xs text-amber-800">{lastResult.warning}</p> : null}
          <div className="mt-3 flex flex-wrap gap-2">
            <Link
              href={`/exam?path=${encodeURIComponent(lastResult.markdown_path)}`}
              aria-label={`Open report for ${lastResult.provider.name} in Exam Room Mode`}
              className="inline-flex min-h-11 items-center rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700"
            >
              Open in Exam Room Mode
            </Link>
          </div>
        </div>
      ) : null}

      <section className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-bold">Upcoming providers</h2>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              aria-label="Import from calendar"
              onClick={() => void importCalDav()}
              disabled={calendarBusy !== null}
              className="min-h-10 rounded-lg bg-slate-900 px-3 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
            >
              Import from calendar
            </button>
            <button
              type="button"
              aria-label="Export visits (.ics)"
              onClick={() => void exportVisits()}
              disabled={exportBusy || calendarBusy !== null}
              className="min-h-10 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              {exportBusy ? "Exporting…" : "Export visits (.ics)"}
            </button>
            <button
              type="button"
              aria-label="Refresh providers and reports"
              onClick={() => void load()}
              className="min-h-10 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            >
              Refresh
            </button>
          </div>
        </div>

        <div aria-live="polite">
          {loading ? <p className="text-sm text-slate-600">Loading providers…</p> : null}
        </div>

        {!loading && providers.length === 0 ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-4 text-sm text-slate-600">
            No provider notes found in <code>05_Providers/</code>. Add a provider note in Obsidian with{" "}
            <code>type: provider</code>, <code>name</code>, and <code>last_visit</code> / <code>next_visit</code>.
          </div>
        ) : null}

        <label className="flex items-start gap-2 rounded-xl border border-slate-200 bg-white p-3 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={embedImages}
            onChange={(e) => setEmbedImages(e.target.checked)}
            className="mt-0.5 h-4 w-4"
          />
          <span>
            <span className="font-semibold text-slate-900">
              Embed linked photos in the PDF and offline HTML
            </span>
            <span className="block text-xs text-slate-500">
              Photos linked from symptoms since the last visit are included as base64 data
              URIs (no network fetch). Photos over the size cap or in unsupported formats
              are skipped and listed. The Markdown keeps its links.
            </span>
          </span>
        </label>

        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 text-xs">
          <label htmlFor="ics-file-input" className="font-semibold text-slate-800">
            Offline fallback: import an ICS file
          </label>
          <input
            id="ics-file-input"
            ref={icsInputRef}
            type="file"
            accept=".ics,text/calendar"
            className="text-xs"
          />
          <button
            type="button"
            onClick={() => void importIcs()}
            disabled={calendarBusy !== null}
            className="min-h-10 rounded-lg border border-slate-300 px-3 text-xs font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
          >
            {calendarBusy === "ics" ? "Importing ICS…" : "Import ICS file"}
          </button>
          <span className="text-slate-500">
            Works offline; provider dates use the same strict matching as CalDAV.
          </span>
        </div>

        <div className="grid gap-3 sm:grid-cols-2">
          {providers.map((p) => (
            <div key={p.id} className="rounded-2xl border border-slate-200 bg-white p-4">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <h3 className="truncate text-base font-bold">{p.name}</h3>
                  {p.specialty ? <p className="text-sm text-slate-600">{p.specialty}</p> : null}
                </div>
                {p.next_visit ? (
                  <span className="shrink-0 rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-800">
                    next {fmtDate(p.next_visit)}
                  </span>
                ) : null}
              </div>
              <p className="mt-2 text-xs text-slate-600">
                Last visit: {fmtDate(p.last_visit)}
                {p.focus_areas.length ? ` · Focus: ${p.focus_areas.join(", ")}` : ""}
              </p>
              <button
                type="button"
                aria-label={`Generate update report for ${p.name}`}
                onClick={() => void generate(p)}
                disabled={busyId !== null}
                className="mt-3 min-h-11 w-full rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
              >
                {busyId === p.id ? "Generating report…" : "Generate Update Report"}
              </button>
            </div>
          ))}
        </div>
      </section>

      <section className="space-y-2">
        <h2 className="text-lg font-bold">Generated reports</h2>
        {!loading && reports.length === 0 ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-4 text-sm text-slate-600">
            No reports yet. Generate one above before your next appointment — it saves a Markdown and PDF copy
            into <code>06_Reports/</code> for offline use.
          </div>
        ) : null}
        <ul className="space-y-2">
          {reports.map((r) => (
            <li
              key={r.markdown_path}
              className="flex flex-col gap-2 rounded-2xl border border-slate-200 bg-white p-4 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-bold">
                  {r.provider || "Provider"} — {fmtDate(r.generated)}
                </p>
                <p className="truncate text-xs text-slate-500">{r.markdown_path}</p>
                <p className="text-xs text-slate-600">
                  {r.symptom_count ?? 0} symptom note(s) · {r.pdf_path ? "PDF ready" : "no PDF"} ·{" "}
                  {r.html_path ? "offline HTML ready" : "no offline HTML"}
                  {r.embedded_images
                    ? ` · ${r.embedded_images} embedded photo${r.embedded_images === 1 ? "" : "s"}`
                    : ""}
                </p>
              </div>
              <div className="flex shrink-0 gap-2">
                <Link
                  href={`/exam?path=${encodeURIComponent(r.markdown_path)}`}
                  aria-label={`Open ${r.provider || "provider"} report from ${fmtDate(r.generated)} in Exam Room Mode`}
                  className="inline-flex min-h-11 items-center rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700"
                >
                  Exam Room
                </Link>
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
