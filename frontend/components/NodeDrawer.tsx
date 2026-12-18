"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import CorrectionEditor from "@/components/CorrectionEditor";
import SafeMarkdown, { AuthImage } from "@/components/SafeMarkdown";
import { apiGet, errorMessage } from "@/lib/api";
import type { ClinicalTerm, NodeDetail, RelatedEdge } from "@/lib/types";

function Unwiki(text: string): string {
  const t = text.trim();
  const m = t.match(/^\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]$/);
  return (m ? m[1] : t).replace(/^\/+/, "").trim();
}

function edgeBadge(type: string): string {
  switch (type) {
    case "temporal":
      return "bg-orange-100 text-orange-800";
    case "semantic":
      return "bg-violet-100 text-violet-800";
    case "media":
      return "bg-amber-100 text-amber-800";
    default:
      return "bg-slate-100 text-slate-700";
  }
}

export default function NodeDrawer({
  nodeId,
  onClose,
  onSelect,
}: {
  nodeId: string | null;
  onClose: () => void;
  onSelect: (id: string) => void;
}) {
  const [detail, setDetail] = useState<NodeDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const panelRef = useRef<HTMLElement | null>(null);
  const closeRef = useRef<HTMLButtonElement | null>(null);
  const openerRef = useRef<HTMLElement | null>(null);

  const close = useCallback(() => {
    onClose();
    // Return focus to whatever opened the drawer (a graph node, a link…).
    openerRef.current?.focus?.();
  }, [onClose]);

  // Dialog behaviour: remember the opener, focus Close on open, keep Tab
  // inside the panel, Esc closes.
  useEffect(() => {
    if (!nodeId) return;
    if (!openerRef.current || !panelRef.current?.contains(openerRef.current)) {
      const active = document.activeElement;
      if (active instanceof HTMLElement && !panelRef.current?.contains(active)) {
        openerRef.current = active;
      }
    }
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        close();
        return;
      }
      if (e.key !== "Tab" || !panelRef.current) return;
      const focusable = Array.from(
        panelRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter((el) => el.offsetParent !== null || el === document.activeElement);
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
    // Only on open / node change, not on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodeId]);

  useEffect(() => {
    if (!nodeId) {
      setDetail(null);
      setError(null);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setDetail(null);
    setError(null);
    setLoading(true);
    apiGet<NodeDetail>(`/api/graph/node/${encodeURIComponent(nodeId)}`)
      .then((d) => {
        if (!cancelled) setDetail(d);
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
  }, [nodeId]);

  const images = useMemo(() => {
    if (!detail) return [] as string[];
    const out: string[] = [];
    if (detail.type === "media" && detail.path) out.push(detail.path);
    const meta = detail.meta ?? {};
    const rel = meta["related_media"];
    if (Array.isArray(rel)) {
      for (const raw of rel) {
        const p = Unwiki(String(raw));
        if (p && !out.includes(p)) out.push(p);
      }
    }
    return out;
  }, [detail]);

  const terms: ClinicalTerm[] = useMemo(() => {
    const meta = (detail?.meta ?? {}) as Record<string, unknown>;
    const raw = meta["clinical_terms"];
    if (!Array.isArray(raw)) return [];
    return raw
      .filter((t): t is Record<string, unknown> => Boolean(t) && typeof t === "object")
      .map((t) => ({ term: String(t["term"] ?? ""), code_hint: t["code_hint"] ? String(t["code_hint"]) : undefined }))
      .filter((t) => t.term);
  }, [detail]);

  if (!nodeId) return null;

  const meta = (detail?.meta ?? {}) as Record<string, unknown>;
  const date = typeof meta["date"] === "string" ? meta["date"] : null;
  const severity = typeof meta["severity"] === "number" ? meta["severity"] : null;
  const systems = Array.isArray(meta["body_systems"]) ? (meta["body_systems"] as unknown[]).map(String) : [];
  const body = detail?.body ?? "";
  const links: RelatedEdge[] = detail?.related ?? [];

  return (
    <>
      <div
        aria-hidden="true"
        onClick={close}
        className="fixed inset-0 z-30 cursor-default bg-slate-900/20"
      />
      <aside
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="node-drawer-title"
        className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-slate-200 bg-white shadow-2xl"
      >
        <div className="flex items-start justify-between gap-2 border-b border-slate-200 px-4 py-3">
          <div className="min-w-0">
            <div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
              {detail?.type ?? "note"}
            </div>
            <h2 id="node-drawer-title" className="break-words text-lg font-bold leading-tight">{detail?.label ?? "Loading…"}</h2>
            {detail?.path ? <p className="mt-0.5 truncate text-xs text-slate-500">{detail.path}</p> : null}
          </div>
          <button
            type="button"
            ref={closeRef}
            onClick={close}
            aria-label="Close node details"
            className="min-h-10 shrink-0 rounded-lg border border-slate-300 px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50"
          >
            Close
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-4 py-4 text-sm">
          <div aria-live="polite">
            {loading ? <p className="text-slate-600">Loading note…</p> : null}
            {error ? (
              <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-800">{error}</div>
            ) : null}
          </div>

          {detail ? (
            <>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                {date ? (
                  <span className="rounded-full bg-slate-100 px-2.5 py-1 font-medium text-slate-700">{date}</span>
                ) : null}
                {severity !== null ? (
                  <span className="rounded-full bg-red-100 px-2.5 py-1 font-semibold text-red-800">
                    severity {severity}/10
                  </span>
                ) : null}
                {systems.map((s) => (
                  <span key={s} className="rounded-full bg-sky-100 px-2.5 py-1 font-medium text-sky-800">
                    {s}
                  </span>
                ))}
              </div>

              {detail.type === "symptom" ? (
                <section>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                    Clinical terminology reference
                  </h3>
                  <CorrectionEditor
                    key={detail.id}
                    noteId={detail.id}
                    initialSeverity={severity}
                    initialTerms={terms}
                    onSaved={({ severity: nextSeverity, terms: nextTerms }) =>
                      setDetail((prev) =>
                        prev
                          ? {
                              ...prev,
                              meta: {
                                ...(prev.meta ?? {}),
                                severity: nextSeverity,
                                clinical_terms: nextTerms.map((term) => ({ term })),
                              },
                            }
                          : prev,
                      )
                    }
                  />
                  <p className="mt-1 text-[11px] text-slate-500">
                    Patient-reported summary reference — not a diagnosis.
                  </p>
                </section>
              ) : terms.length > 0 ? (
                <section>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                    Clinical terminology reference
                  </h3>
                  <ul className="mt-1.5 space-y-1">
                    {terms.map((t) => (
                      <li key={t.term} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                        <span className="font-medium text-slate-800">{t.term}</span>
                        {t.code_hint ? (
                          <span className="ml-2 text-xs text-slate-500">{t.code_hint}</span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                  <p className="mt-1 text-[11px] text-slate-500">
                    Patient-reported summary reference — not a diagnosis.
                  </p>
                </section>
              ) : null}

              {images.length > 0 ? (
                <section className="space-y-2">
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">Photos</h3>
                  {images.map((rel, i) => (
                    <AuthImage
                      key={rel}
                      path={`/api/media?path=${encodeURIComponent(rel)}`}
                      alt={
                        images.length > 1
                          ? `Photo ${i + 1} of ${images.length} attached to “${detail.label}”`
                          : `Photo attached to “${detail.label}”`
                      }
                      className="max-h-72 w-full rounded-xl border border-slate-200 object-contain"
                    />
                  ))}
                </section>
              ) : null}

              {links.length > 0 ? (
                <section>
                  <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                    Why this is connected
                  </h3>
                  <ul className="mt-1.5 space-y-2">
                    {links.map((e, i) => (
                      <li key={`${e.neighbor_id}-${e.type}-${i}`}>
                        <button
                          type="button"
                          onClick={() => onSelect(e.neighbor_id)}
                          className="w-full rounded-lg border border-slate-200 bg-white p-2.5 text-left hover:bg-slate-50"
                        >
                          <span className="flex items-center gap-2">
                            <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${edgeBadge(e.type)}`}>
                              {e.type}
                            </span>
                            <span className="truncate font-semibold text-slate-800">
                              {e.neighbor_label ?? e.neighbor_id}
                            </span>
                          </span>
                          {e.label ? <span className="mt-1 block text-xs text-slate-600">{e.label}</span> : null}
                        </button>
                      </li>
                    ))}
                  </ul>
                </section>
              ) : null}

              {body.trim() ? (
                <section className="prose-report rounded-xl border border-slate-200 bg-white p-3">
                  <SafeMarkdown>{body}</SafeMarkdown>
                </section>
              ) : (
                <p className="text-xs text-slate-500">No note body is stored for this node.</p>
              )}
            </>
          ) : null}
        </div>
      </aside>
    </>
  );
}
