"use client";

/**
 * Patient correction UI for the extracted severity / clinical terms.
 *
 * Extraction is a guess; this is the trust interaction that lets the patient
 * fix it. Severity is a 1–10 selector plus "Not stated" (null). Clinical
 * terms are removable chips, and new terms can be added by typing — the Hub
 * allowlist-filters them (PATCH /api/notes/{id}) and returns dropped_terms,
 * which we surface verbatim so nothing the patient typed vanishes silently.
 */
import { useId, useMemo, useState } from "react";
import { apiPatch, errorMessage } from "@/lib/api";
import type { ClinicalTerm, NoteCorrectionResponse } from "@/lib/types";

function termName(t: string | ClinicalTerm): string {
  return typeof t === "string" ? t : t.term;
}

export default function CorrectionEditor({
  noteId,
  initialSeverity,
  initialTerms,
  onSaved,
}: {
  noteId: string;
  initialSeverity: number | null;
  initialTerms: (string | ClinicalTerm)[];
  onSaved?: (result: { severity: number | null; terms: string[] }) => void;
}) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const severityId = `severity-${uid}`;
  const addTermId = `add-term-${uid}`;

  const codeHints = useMemo(() => {
    const map = new Map<string, string>();
    for (const t of initialTerms) {
      if (typeof t !== "string" && t.code_hint) map.set(t.term.toLowerCase(), t.code_hint);
    }
    return map;
  }, [initialTerms]);

  const [severity, setSeverity] = useState<number | null>(initialSeverity);
  const [terms, setTerms] = useState<string[]>(() => initialTerms.map(termName).filter(Boolean));
  const [baseline, setBaseline] = useState<{ severity: number | null; terms: string[] }>(() => ({
    severity: initialSeverity,
    terms: initialTerms.map(termName).filter(Boolean),
  }));
  const [newTerm, setNewTerm] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const dirty =
    severity !== baseline.severity ||
    terms.length !== baseline.terms.length ||
    terms.some((t, i) => t !== baseline.terms[i]);

  const addTerm = () => {
    const value = newTerm.trim();
    if (!value) return;
    if (terms.some((t) => t.toLowerCase() === value.toLowerCase())) {
      setStatus(`“${value}” is already listed.`);
      setNewTerm("");
      return;
    }
    setTerms((prev) => [...prev, value]);
    setNewTerm("");
    setStatus(null);
    setError(null);
  };

  const removeTerm = (term: string) => {
    setTerms((prev) => prev.filter((t) => t !== term));
    setStatus(null);
    setError(null);
  };

  const save = async () => {
    setBusy(true);
    setStatus(null);
    setError(null);
    try {
      const res = await apiPatch<NoteCorrectionResponse>(
        `/api/notes/${encodeURIComponent(noteId)}`,
        { severity, clinical_terms: terms },
      );
      const savedTerms = (res.clinical_terms ?? []).map(termName).filter(Boolean);
      const savedSeverity = typeof res.severity === "number" ? res.severity : null;
      setSeverity(savedSeverity);
      setTerms(savedTerms);
      setBaseline({ severity: savedSeverity, terms: savedTerms });
      const dropped = res.dropped_terms ?? [];
      setStatus(
        dropped.length > 0
          ? `Corrections saved. Not in the terminology reference, so not saved: ${dropped.join(", ")}.`
          : "Corrections saved.",
      );
      onSaved?.({ severity: savedSeverity, terms: savedTerms });
    } catch (err) {
      setError(`Could not save corrections. ${errorMessage(err)}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      aria-label="Check the extracted severity and clinical terms"
      className="mt-3 rounded-xl border border-slate-200 bg-white p-3"
    >
      <h3 className="text-sm font-semibold text-slate-900">Check what was extracted</h3>
      <p className="mt-0.5 text-xs text-slate-600">
        Fix anything that isn&apos;t right — your correction replaces the guess.
      </p>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <label htmlFor={severityId} className="text-sm font-medium text-slate-800">
          Severity
        </label>
        <select
          id={severityId}
          value={severity === null ? "" : String(severity)}
          onChange={(e) => {
            setSeverity(e.target.value === "" ? null : Number(e.target.value));
            setStatus(null);
            setError(null);
          }}
          className="min-h-11 rounded-lg border border-slate-300 bg-white px-2 text-sm outline-none focus:border-slate-900"
        >
          <option value="">Not stated</option>
          {Array.from({ length: 10 }, (_, i) => i + 1).map((n) => (
            <option key={n} value={n}>
              {n}/10
            </option>
          ))}
        </select>
        {severity === null ? (
          <span className="text-xs text-slate-500">No severity was stated.</span>
        ) : null}
      </div>

      <div className="mt-3">
        <span id={`${addTermId}-label`} className="text-sm font-medium text-slate-800">
          Clinical terms
        </span>
        {terms.length > 0 ? (
          <ul aria-label="Clinical terms" className="mt-1.5 flex flex-wrap gap-1.5">
            {terms.map((term) => (
              <li
                key={term}
                className="inline-flex items-center gap-1 rounded-full border border-slate-300 bg-slate-50 py-1 pl-3 pr-1 text-sm text-slate-800"
              >
                <span>
                  {term}
                  {codeHints.get(term.toLowerCase()) ? (
                    <span className="ml-1 text-xs text-slate-500">
                      ({codeHints.get(term.toLowerCase())})
                    </span>
                  ) : null}
                </span>
                <button
                  type="button"
                  onClick={() => removeTerm(term)}
                  aria-label={`Remove clinical term ${term}`}
                  className="flex h-7 w-7 items-center justify-center rounded-full text-base leading-none text-slate-600 hover:bg-slate-200"
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs text-slate-500">No clinical terms listed.</p>
        )}

        <div className="mt-2 flex flex-wrap items-center gap-2">
          <label htmlFor={addTermId} className="sr-only">
            Add a clinical term
          </label>
          <input
            id={addTermId}
            value={newTerm}
            onChange={(e) => setNewTerm(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                addTerm();
              }
            }}
            placeholder="Add a term, e.g. vertigo"
            autoComplete="off"
            className="min-h-11 min-w-0 flex-1 rounded-lg border border-slate-300 px-3 text-sm outline-none focus:border-slate-900"
          />
          <button
            type="button"
            onClick={addTerm}
            disabled={!newTerm.trim()}
            className="min-h-11 rounded-lg border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
          >
            Add term
          </button>
        </div>
        <p className="mt-1 text-xs text-slate-500">
          Terms are checked against the terminology reference when you save; anything not in it is
          reported back, not silently kept.
        </p>
      </div>

      <button
        type="button"
        onClick={() => void save()}
        disabled={busy || !dirty}
        className="mt-3 min-h-11 rounded-xl bg-slate-900 px-5 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
      >
        {busy ? "Saving corrections…" : "Save corrections"}
      </button>

      <div aria-live="polite">
        {status ? <p className="mt-2 text-sm text-emerald-800">{status}</p> : null}
        {error ? <p className="mt-2 text-sm text-red-800">{error}</p> : null}
      </div>
    </section>
  );
}
