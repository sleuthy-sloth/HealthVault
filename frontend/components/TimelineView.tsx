"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { apiGet, errorMessage } from "@/lib/api";
import type { TimelineEntry, TimelineResponse } from "@/lib/types";

const RANGE_OPTIONS = [3, 6, 12] as const;
type RangeMonths = (typeof RANGE_OPTIONS)[number];

function fmtDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function TimelineChart({ data }: { data: TimelineResponse }) {
  const points = data.severity_points;
  const markers = data.medication_markers;
  const width = Math.max(680, 180 + points.length * 56);
  const height = 280;
  const padL = 44;
  const padR = 20;
  const padT = 30;
  const padB = 38;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const startMs = new Date(data.start).getTime();
  const endMs = new Date(data.end).getTime();
  const span = Math.max(1, endMs - startMs);

  const xFor = (iso: string) => {
    const t = new Date(iso).getTime();
    const ratio = Math.min(1, Math.max(0, (t - startMs) / span));
    return padL + ratio * plotW;
  };
  const yFor = (severity: number) => padT + ((10 - severity) / 9) * plotH;

  const values = points.map((p) => p.severity);
  const bandMin = values.length ? Math.min(...values) : null;
  const bandMax = values.length ? Math.max(...values) : null;
  const linePath = points
    .map((p, i) => `${i === 0 ? "M" : "L"} ${xFor(p.date).toFixed(1)} ${yFor(p.severity).toFixed(1)}`)
    .join(" ");
  const axisDates = [
    data.start,
    new Date(startMs + span / 2).toISOString(),
    data.end,
  ];

  return (
    <figure className="rounded-2xl border border-slate-200 bg-white p-3">
      <figcaption className="mb-2 text-xs text-slate-600">
        Soft red band = observed severity range · red line/dots = severity (1–10, labeled) ·
        blue markers = medication changes
      </figcaption>
      {points.length === 0 && markers.length === 0 ? (
        <p className="p-4 text-sm text-slate-600">No chart data in this range.</p>
      ) : (
        <div className="overflow-x-auto">
          <svg
            data-testid="timeline-chart"
            role="img"
            aria-label={`Severity over time with ${markers.length} medication change marker${
              markers.length === 1 ? "" : "s"
            }`}
            width={width}
            height={height}
            viewBox={`0 0 ${width} ${height}`}
            className="block"
          >
            <title>Severity and medication changes over time</title>
            {[1, 4, 7, 10].map((level) => (
              <g key={level}>
                <line
                  x1={padL}
                  x2={width - padR}
                  y1={yFor(level)}
                  y2={yFor(level)}
                  stroke="var(--timeline-grid)"
                  strokeWidth={1}
                />
                <text
                  x={padL - 8}
                  y={yFor(level) + 4}
                  textAnchor="end"
                  fontSize={11}
                  fill="var(--timeline-axis)"
                >
                  {level}
                </text>
              </g>
            ))}

            {bandMin !== null && bandMax !== null && bandMax > bandMin ? (
              <rect
                data-testid="severity-band"
                x={padL}
                y={yFor(bandMax)}
                width={plotW}
                height={Math.max(2, yFor(bandMin) - yFor(bandMax))}
                fill="var(--timeline-band)"
              />
            ) : null}

            {markers.map((marker, index) => {
              const x = xFor(marker.date);
              return (
                <g key={`${marker.id}-${marker.date}-${index}`} data-testid="med-marker">
                  <title>{`${marker.label} (${marker.date.slice(0, 10)})`}</title>
                  <line
                    x1={x}
                    x2={x}
                    y1={padT}
                    y2={height - padB}
                    stroke="var(--timeline-med)"
                    strokeWidth={1.5}
                    strokeDasharray="4 4"
                  />
                  <circle cx={x} cy={padT - 10} r={5} fill="var(--timeline-med)" />
                </g>
              );
            })}

            {points.length > 1 ? (
              <path d={linePath} fill="none" stroke="var(--timeline-severity)" strokeWidth={2} />
            ) : null}

            {points.map((point, index) => {
              const x = xFor(point.date);
              const y = yFor(point.severity);
              return (
                <g key={`${point.id}-${point.date}-${index}`} data-testid="severity-point">
                  <title>{`${point.severity}/10 on ${point.date.slice(0, 10)}`}</title>
                  <circle
                    cx={x}
                    cy={y}
                    r={5}
                    fill="var(--timeline-severity)"
                    stroke="var(--timeline-point-ring)"
                    strokeWidth={1.5}
                  />
                  <text
                    data-testid="severity-point-label"
                    x={x}
                    y={Math.max(12, y - 10)}
                    textAnchor="middle"
                    fontSize={11}
                    fontWeight={700}
                    fill="var(--timeline-severity-label)"
                  >
                    {point.severity}
                  </text>
                </g>
              );
            })}

            <line
              x1={padL}
              x2={width - padR}
              y1={height - padB}
              y2={height - padB}
              stroke="var(--timeline-axis)"
            />
            {axisDates.map((iso, index) => (
              <text
                key={index}
                x={index === 0 ? padL : index === 1 ? padL + plotW / 2 : width - padR}
                y={height - padB + 20}
                textAnchor={index === 0 ? "start" : index === 2 ? "end" : "middle"}
                fontSize={11}
                fill="var(--timeline-axis)"
              >
                {iso.slice(0, 10)}
              </text>
            ))}
          </svg>
        </div>
      )}
    </figure>
  );
}

function entryKey(entry: TimelineEntry): string {
  return `${entry.type}-${entry.id}-${entry.date}`;
}

export default function TimelineView() {
  const [months, setMonths] = useState<RangeMonths>(6);
  const [data, setData] = useState<TimelineResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    setData(null);
    try {
      const res = await apiGet<TimelineResponse>(`/api/timeline?months=${months}`);
      setData(res);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [months]);

  useEffect(() => {
    void load();
  }, [load]);

  const toggleExpanded = (key: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Date range" className="flex flex-wrap items-center gap-1">
          {RANGE_OPTIONS.map((option) => (
            <button
              key={option}
              type="button"
              aria-pressed={months === option}
              onClick={() => setMonths(option)}
              className={`min-h-11 rounded-xl border px-4 text-sm font-semibold ${
                months === option
                  ? "border-slate-900 bg-slate-900 text-white"
                  : "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"
              }`}
            >
              {option} months
            </button>
          ))}
        </div>
        <Link
          href="/search"
          className="ml-auto inline-flex min-h-11 items-center rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50"
        >
          Open in search
        </Link>
      </div>

      <div aria-live="polite" className="space-y-2">
        {loading ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
            Loading timeline…
          </div>
        ) : null}
        {error ? (
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
            <p>{error}</p>
            <button
              type="button"
              onClick={() => void load()}
              className="mt-2 min-h-11 rounded-xl border border-red-300 bg-white px-4 text-sm font-semibold text-red-800 hover:bg-red-100"
            >
              Try again
            </button>
          </div>
        ) : null}
      </div>

      {data && !loading && !error ? (
        <>
          <p className="text-sm text-slate-700">
            Showing {data.symptom_count} symptom{data.symptom_count === 1 ? "" : "s"} and{" "}
            {data.medication_change_count} medication change
            {data.medication_change_count === 1 ? "" : "s"} from {fmtDate(data.start)} to{" "}
            {fmtDate(data.end)}.
          </p>

          {data.entries.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
              No symptoms or medication changes in the last {data.months} months.
            </div>
          ) : (
            <>
              <TimelineChart data={data} />

              <ul className="space-y-2">
                {data.entries.map((entry) => {
                  const key = entryKey(entry);
                  const isExpanded = expanded.has(key);
                  const isSymptom = entry.type === "symptom";
                  return (
                    <li
                      key={key}
                      className="rounded-2xl border border-slate-200 bg-white p-4"
                      data-testid={`timeline-entry-${entry.type}`}
                    >
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2 text-xs">
                            <span className="font-semibold text-slate-600">
                              {fmtDate(entry.date)}
                            </span>
                            <span
                              className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${
                                isSymptom
                                  ? "bg-red-100 text-red-800"
                                  : "bg-blue-100 text-blue-800"
                              }`}
                            >
                              {isSymptom ? "Symptom" : "Medication"}
                            </span>
                            {typeof entry.severity === "number" ? (
                              <span className="rounded-full bg-red-100 px-2 py-0.5 font-semibold text-red-800">
                                Severity {entry.severity}/10
                              </span>
                            ) : null}
                          </div>
                          <h3 className="mt-1 break-words text-base font-bold text-slate-900">
                            {entry.title}
                          </h3>
                          {isExpanded ? (
                            <p className="mt-2 whitespace-pre-wrap break-words text-sm text-slate-700">
                              {entry.snippet || "No details in this note."}
                            </p>
                          ) : null}
                        </div>
                        <div className="flex shrink-0 flex-col gap-2 sm:items-end">
                          <button
                            type="button"
                            aria-expanded={isExpanded}
                            aria-label={`${isExpanded ? "Hide" : "Show"} details for ${entry.title}`}
                            onClick={() => toggleExpanded(key)}
                            className="inline-flex min-h-11 w-full items-center justify-center rounded-xl border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-800 hover:bg-slate-50 sm:w-auto"
                          >
                            {isExpanded ? "Hide details" : "Details"}
                          </button>
                          <Link
                            href={`/?node=${encodeURIComponent(entry.id)}`}
                            aria-label={`Open ${entry.title} in the Mind Map`}
                            className="inline-flex min-h-11 w-full items-center justify-center rounded-xl bg-slate-900 px-3 text-sm font-semibold text-white hover:bg-slate-700 sm:w-auto"
                          >
                            Open in Mind Map
                          </Link>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </>
      ) : null}
    </div>
  );
}
