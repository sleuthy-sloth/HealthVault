"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { apiGet, apiPost, errorMessage } from "@/lib/api";
import type { GeneratedReport, Provider, ReportSummary } from "@/lib/types";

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

  const generate = async (provider: Provider) => {
    setBusyId(provider.id);
    setError(null);
    setLastResult(null);
    try {
      const result = await apiPost<GeneratedReport>(
        `/api/reports/generate/${encodeURIComponent(provider.id)}`,
        {},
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

  return (
    <div className="space-y-5">
      <div aria-live="polite">
        {error ? (
          <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>
        ) : null}
        {busyId ? <p className="text-sm text-slate-600">Generating report…</p> : null}
      </div>

      {lastResult ? (
        <div aria-live="polite" className="rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
          <p className="font-semibold">Report ready for {lastResult.provider.name}</p>
          <p className="mt-1 text-xs">
            Saved to {lastResult.markdown_path}
            {lastResult.pdf_path ? ` and ${lastResult.pdf_path}` : " (PDF not generated)"}
          </p>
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
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-bold">Upcoming providers</h2>
          <button
            type="button"
            aria-label="Refresh providers and reports"
            onClick={() => void load()}
            className="min-h-10 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            Refresh
          </button>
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
                  {r.symptom_count ?? 0} symptom note(s) · {r.pdf_path ? "PDF ready" : "Markdown only"}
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
