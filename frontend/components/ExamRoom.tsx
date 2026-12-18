"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import SafeMarkdown from "@/components/SafeMarkdown";
import { apiBlobUrl, apiGet, errorMessage } from "@/lib/api";
import type { ReportContent } from "@/lib/types";

export default function ExamRoom() {
  const params = useSearchParams();
  const path = params.get("path") ?? "";
  const [content, setContent] = useState<ReportContent | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showScripts, setShowScripts] = useState(false);

  useEffect(() => {
    if (!path) {
      setError("No report selected. Go to Reports and tap Exam Room on a report.");
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    setContent(null);
    apiGet<ReportContent>(`/api/reports/content?path=${encodeURIComponent(path)}`)
      .then((c) => {
        if (!cancelled) setContent(c);
      })
      .catch((err) => {
        if (!cancelled) setError(errorMessage(err));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [path]);

  const snippets = useMemo(() => {
    if (!content) return { questions: "", script: "" };
    const q = content.markdown.match(/## Questions to consider asking\s*\n([\s\S]*?)(?=\n## |$)/);
    const s = content.markdown.match(/## Advocacy & charting script\s*\n([\s\S]*?)(?=\n## |$)/);
    return { questions: q ? q[1].trim() : "", script: s ? s[1].trim() : "" };
  }, [content]);

  const pdfPath = content?.pdf_path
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
          onClick={() => setShowScripts((v) => !v)}
          disabled={!content}
          className="min-h-11 rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {showScripts ? "Hide scripts" : "Advocacy & Charting Scripts"}
        </button>
      </div>

      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
          Loading report…
        </div>
      ) : null}

      {error ? (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">{error}</div>
      ) : null}

      {content ? (
        <>
          <article className="prose-report mx-auto max-w-3xl rounded-2xl border border-slate-300 bg-white p-5 sm:p-8">
            <SafeMarkdown>{content.markdown}</SafeMarkdown>
            {!content.markdown.toLowerCase().includes("not a medical diagnosis") ? (
              <p className="mt-4 border-t border-slate-200 pt-3 text-xs text-slate-500">
                Patient-Reported Symptom Summary &amp; Clinical Terminology Reference — not a medical diagnosis.
              </p>
            ) : null}
          </article>

          {showScripts ? (
            <aside className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-slate-300 bg-white shadow-2xl">
              <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
                <h2 className="text-base font-bold">Advocacy &amp; Charting Scripts</h2>
                <button
                  type="button"
                  onClick={() => setShowScripts(false)}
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
