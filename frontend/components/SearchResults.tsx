"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { apiGet, errorMessage } from "@/lib/api";
import type { SearchResponse, SearchResult } from "@/lib/types";

const TYPE_LABEL: Record<string, string> = {
  symptom: "Symptom",
  medication: "Medication",
  provider: "Provider",
  research: "Research",
};

const TYPE_CLASS: Record<string, string> = {
  symptom: "bg-red-100 text-red-800",
  medication: "bg-blue-100 text-blue-800",
  provider: "bg-emerald-100 text-emerald-800",
  research: "bg-violet-100 text-violet-800",
};

function HighlightedSnippet({ result }: { result: SearchResult }) {
  const spans = Array.isArray(result.highlights) ? result.highlights : [];
  const text = result.snippet ?? "";
  const parts: ReactNode[] = [];
  let cursor = 0;
  spans.forEach((span, index) => {
    const start = Math.max(cursor, Math.min(text.length, span.start));
    const end = Math.max(start, Math.min(text.length, span.end));
    if (start > cursor) parts.push(text.slice(cursor, start));
    if (end > start) {
      parts.push(
        <mark key={`${start}-${end}-${index}`} className="rounded bg-amber-200 px-0.5 text-slate-900">
          {text.slice(start, end)}
        </mark>,
      );
    }
    cursor = end;
  });
  if (cursor < text.length) parts.push(text.slice(cursor));
  return <p className="mt-1 break-words text-sm leading-relaxed text-slate-700">{parts}</p>;
}

export default function SearchResults() {
  const params = useSearchParams();
  const q = (params.get("q") ?? "").trim();
  const [data, setData] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(async () => {
    if (!q) {
      setData(null);
      setError(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await apiGet<SearchResponse>(`/api/search?q=${encodeURIComponent(q)}`);
      setData(res);
    } catch (err) {
      setData(null);
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [q]);

  useEffect(() => {
    void run();
  }, [run]);

  if (!q) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-4 text-sm text-slate-600">
        Type a word or phrase in the header search box to search symptoms, medications,
        providers and research in your vault.
      </div>
    );
  }

  return (
    <div className="space-y-4" aria-live="polite">
      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
          Searching your local vault…
        </div>
      ) : null}

      {error ? (
        <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          <p>{error}</p>
          <button
            type="button"
            onClick={() => void run()}
            className="mt-2 min-h-11 rounded-xl border border-red-300 bg-white px-4 text-sm font-semibold text-red-800 hover:bg-red-100"
          >
            Try again
          </button>
        </div>
      ) : null}

      {data && !loading && !error ? (
        <>
          <p className="text-sm text-slate-700">
            {data.total} result{data.total === 1 ? "" : "s"} for{" "}
            <span className="font-semibold">“{data.query}”</span>
            {data.truncated ? " (showing the first 50)" : ""}.
          </p>
          <p className="text-xs text-slate-500">
            {Object.entries(data.counts)
              .filter(([, n]) => n > 0)
              .map(([type, n]) => `${n} ${TYPE_LABEL[type] ?? type}${n === 1 ? "" : "s"}`)
              .join(" · ") || "No matching notes."}
          </p>

          {data.results.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-4 text-sm text-slate-600">
              No symptom, medication, provider or research notes match “{data.query}”. All
              terms must appear in the same note.
            </div>
          ) : (
            <ul className="space-y-2">
              {data.results.map((result) => (
                <li
                  key={`${result.type}-${result.id}`}
                  className="rounded-2xl border border-slate-200 bg-white p-4"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${
                        TYPE_CLASS[result.type] ?? "bg-slate-100 text-slate-700"
                      }`}
                    >
                      {TYPE_LABEL[result.type] ?? result.type}
                    </span>
                    <h2 className="min-w-0 break-words text-base font-bold text-slate-900">
                      {result.title}
                    </h2>
                  </div>
                  <p className="mt-0.5 break-all text-xs text-slate-500">{result.path}</p>
                  <HighlightedSnippet result={result} />
                  <div className="mt-2">
                    <Link
                      href={`/?node=${encodeURIComponent(result.id)}`}
                      aria-label={`Open ${result.title} in the Mind Map`}
                      className="inline-flex min-h-11 items-center rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700"
                    >
                      Open in Mind Map
                    </Link>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : null}
    </div>
  );
}
