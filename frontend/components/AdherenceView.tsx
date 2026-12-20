"use client";

/**
 * Medication adherence screen.
 *
 * Lists active medications from the vault with pill-shaped Taken / Skipped
 * toggles for today (tap the active choice again to undo), a week/month
 * calendar strip (completed days solid blue, missed days outlined red), a
 * 30-day adherence bar chart, and per-medication percentage summaries.
 * Check-ins are saved to each medication note's `adherence` frontmatter via
 * the Hub (`POST /api/adherence/checkin`) — no network, no AI.
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { apiGet, apiPost, errorMessage } from "@/lib/api";
import type {
  AdherenceChartPoint,
  AdherenceDay,
  AdherenceMedication,
  AdherenceResponse,
} from "@/lib/types";

const PERIODS = [
  { value: "week", label: "Week" },
  { value: "month", label: "Month" },
] as const;

type Period = (typeof PERIODS)[number]["value"];

function parseDay(iso: string): Date {
  return new Date(`${iso.slice(0, 10)}T00:00:00`);
}

function fmtDate(iso: string): string {
  const d = parseDay(iso);
  if (Number.isNaN(d.getTime())) return iso.slice(0, 10);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function fmtTime(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}

function CalendarStrip({ days }: { days: AdherenceDay[] }) {
  return (
    <section
      aria-label="Adherence calendar"
      className="rounded-2xl border border-slate-200 bg-white p-4"
    >
      <h2 className="text-sm font-bold text-slate-900">Calendar strip</h2>
      <p className="mb-2 mt-1 text-xs text-slate-600">
        Solid blue = every dose taken that day · outlined red = a missed day.
      </p>
      <ol className="grid grid-cols-7 gap-1.5" data-testid="adherence-calendar">
        {days.map((day) => (
          <li
            key={day.date}
            data-status={day.status}
            data-testid={`calendar-day-${day.date}`}
            aria-label={`${fmtDate(day.date)}: ${day.status} (${day.taken} taken of ${day.expected}${
              day.skipped ? `, ${day.skipped} skipped` : ""
            })`}
            title={`${day.date} — ${day.status}`}
            className="adherence-day flex min-h-11 flex-col items-center justify-center rounded-lg border-2 px-1 py-1 text-center"
          >
            <span className="text-[10px] font-semibold uppercase">
              {parseDay(day.date).toLocaleDateString(undefined, { weekday: "short" })}
            </span>
            <span className="text-sm font-bold">{day.date.slice(8, 10)}</span>
          </li>
        ))}
      </ol>
    </section>
  );
}

function AdherenceChart({ chart }: { chart: AdherenceChartPoint[] }) {
  const width = 720;
  const height = 200;
  const padL = 34;
  const padR = 12;
  const padT = 22;
  const padB = 28;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const slot = chart.length > 0 ? plotW / chart.length : plotW;
  const barW = Math.max(4, slot - 4);
  const yFor = (percent: number) =>
    padT + plotH - (Math.max(0, Math.min(100, percent)) / 100) * plotH;
  const axisDates =
    chart.length > 0
      ? [chart[0].date, chart[Math.floor((chart.length - 1) / 2)].date, chart[chart.length - 1].date]
      : [];

  return (
    <figure className="adherence-chart rounded-2xl border border-slate-200 bg-white p-3">
      <figcaption className="mb-2 text-xs text-slate-600">
        Adherence over the last 30 days — blue bars show the percentage of active
        medications marked taken each day.
      </figcaption>
      <div className="overflow-x-auto">
        <svg
          data-testid="adherence-chart"
          role="img"
          aria-label="30-day medication adherence bar chart"
          width={width}
          height={height}
          viewBox={`0 0 ${width} ${height}`}
          className="block"
        >
          <title>30-day adherence by day</title>
          {[0, 50, 100].map((tick) => (
            <g key={tick}>
              <line
                className="adherence-grid"
                x1={padL}
                x2={width - padR}
                y1={yFor(tick)}
                y2={yFor(tick)}
                strokeWidth={1}
              />
              <text
                className="adherence-axis"
                x={padL - 8}
                y={yFor(tick) + 4}
                textAnchor="end"
                fontSize={10}
              >
                {tick}%
              </text>
            </g>
          ))}

          {chart.map((point, index) => {
            const x = padL + index * slot;
            const barX = x + (slot - barW) / 2;
            const top = yFor(point.percent);
            return (
              <g key={point.date}>
                <title>{`${point.date}: ${point.percent}% (${point.taken} of ${point.expected} taken)`}</title>
                <rect
                  className="adherence-bar"
                  data-testid="adherence-bar"
                  x={barX}
                  y={top}
                  width={barW}
                  height={Math.max(2, padT + plotH - top)}
                  rx={2}
                />
                <text
                  className="adherence-label"
                  data-testid="adherence-bar-label"
                  x={x + slot / 2}
                  y={Math.max(10, top - 4)}
                  textAnchor="middle"
                  fontSize={9}
                  fontWeight={700}
                >
                  {point.percent}
                </text>
              </g>
            );
          })}

          {axisDates.map((iso, index) => (
            <text
              key={`${iso}-${index}`}
              className="adherence-axis"
              x={index === 0 ? padL : index === 1 ? padL + plotW / 2 : width - padR}
              y={height - padB + 18}
              textAnchor={index === 0 ? "start" : index === 2 ? "end" : "middle"}
              fontSize={10}
            >
              {iso.slice(5, 10)}
            </text>
          ))}
        </svg>
      </div>
    </figure>
  );
}

export default function AdherenceView() {
  const [period, setPeriod] = useState<Period>("week");
  const [data, setData] = useState<AdherenceResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      setError(null);
      try {
        const res = await apiGet<AdherenceResponse>(`/api/adherence?period=${period}`);
        setData(res);
      } catch (err) {
        setError(errorMessage(err));
        if (!silent) setData(null);
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [period],
  );

  useEffect(() => {
    setNotice(null);
    setActionError(null);
    void load();
  }, [load]);

  const checkin = async (med: AdherenceMedication, status: "taken" | "skipped") => {
    const nextStatus = med.today_status === status ? null : status;
    setBusyId(med.id);
    setActionError(null);
    setNotice(null);
    try {
      await apiPost<{ med_id: string; date: string; status: string | null }>(
        "/api/adherence/checkin",
        { med_id: med.id, status: nextStatus, date: data?.today },
      );
      setNotice(
        nextStatus === null
          ? `Cleared today's ${med.name} check-in.`
          : nextStatus === "taken"
            ? `Marked ${med.name} as taken.`
            : `Marked ${med.name} as skipped.`,
      );
      await load(true);
    } catch (err) {
      setActionError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const noDosesLogged =
    data !== null &&
    data.summaries.length > 0 &&
    data.summaries.every((summary) => summary.taken === 0 && summary.skipped === 0);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div
          role="group"
          aria-label="Calendar strip range"
          className="flex flex-wrap items-center gap-1"
        >
          {PERIODS.map((option) => (
            <button
              key={option.value}
              type="button"
              aria-pressed={period === option.value}
              onClick={() => setPeriod(option.value)}
              className={`min-h-11 rounded-xl border px-4 text-sm font-semibold ${
                period === option.value
                  ? "border-slate-900 bg-slate-900 text-white"
                  : "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"
              }`}
            >
              {option.label}
            </button>
          ))}
        </div>
        <Link
          href="/card"
          className="ml-auto inline-flex min-h-11 items-center rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50"
        >
          Open card
        </Link>
      </div>

      <div aria-live="polite" className="space-y-2">
        {loading ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
            Loading adherence…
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
        {notice ? (
          <p className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900">
            {notice}
          </p>
        ) : null}
        {actionError ? (
          <p
            role="alert"
            className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800"
          >
            {actionError}
          </p>
        ) : null}
      </div>

      {data && !loading && !error ? (
        data.medications.length === 0 ? (
          <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
            <p className="text-base font-semibold text-slate-900">
              No active medications to track yet
            </p>
            <p className="mt-1">
              Log your first dose once a medication is active in{" "}
              <code>02_Medications/</code> — its taken and skipped doses will
              show up here.
            </p>
          </div>
        ) : (
          <>
            <section
              aria-label="Today's doses"
              className="rounded-2xl border border-slate-200 bg-white p-4"
            >
              <h2 className="text-lg font-bold tracking-tight">
                Today — {fmtDate(data.today)}
              </h2>
              <p className="mt-1 text-xs text-slate-600">
                Tap Taken or Skipped to log a dose. Tap the active choice again
                to clear it.
              </p>
              <ul className="mt-3 space-y-3">
                {data.medications.map((med) => {
                  const taken = med.today_status === "taken";
                  const skipped = med.today_status === "skipped";
                  const busy = busyId === med.id;
                  const pillIdle =
                    "border-slate-300 bg-white text-slate-800 hover:bg-slate-50";
                  return (
                    <li
                      key={med.id}
                      data-testid={`adherence-row-${med.id}`}
                      className="rounded-xl border border-slate-200 bg-slate-50 p-3"
                    >
                      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className="break-words text-base font-bold text-slate-900">
                              {med.name}
                            </h3>
                            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
                              {med.time_of_day}
                            </span>
                          </div>
                          <p className="mt-0.5 text-xs text-slate-600">
                            {[med.dosage, med.frequency].filter(Boolean).join(" · ") ||
                              "No dosage or frequency recorded"}
                          </p>
                          <p
                            data-testid="dose-status"
                            className="mt-1 text-xs font-medium text-slate-700"
                          >
                            {taken
                              ? `Taken${med.today_at ? ` at ${fmtTime(med.today_at)}` : ""}`
                              : skipped
                                ? `Skipped${med.today_at ? ` at ${fmtTime(med.today_at)}` : ""}`
                                : "Not logged yet"}
                          </p>
                        </div>
                        <div className="flex shrink-0 gap-2">
                          <button
                            type="button"
                            aria-label={`Taken: ${med.name}`}
                            aria-pressed={taken}
                            disabled={busy}
                            onClick={() => void checkin(med, "taken")}
                            className={`min-h-11 rounded-full border px-5 text-sm font-semibold disabled:opacity-50 ${
                              taken
                                ? "border-blue-600 bg-blue-600 text-white hover:bg-blue-700"
                                : pillIdle
                            }`}
                          >
                            Taken
                          </button>
                          <button
                            type="button"
                            aria-label={`Skipped: ${med.name}`}
                            aria-pressed={skipped}
                            disabled={busy}
                            onClick={() => void checkin(med, "skipped")}
                            className={`min-h-11 rounded-full border px-5 text-sm font-semibold disabled:opacity-50 ${
                              skipped
                                ? "border-slate-700 bg-slate-700 text-white hover:bg-slate-800"
                                : pillIdle
                            }`}
                          >
                            Skipped
                          </button>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </section>

            <CalendarStrip days={data.days} />

            {noDosesLogged ? (
              <div
                data-testid="adherence-empty"
                className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600"
              >
                <p className="text-base font-semibold text-slate-900">
                  No doses logged yet
                </p>
                <p className="mt-1">
                  Log your first dose with the Taken or Skipped buttons above —
                  your 30-day chart and per-medication percentages will fill in
                  from there.
                </p>
              </div>
            ) : (
              <AdherenceChart chart={data.chart} />
            )}

            <section
              aria-label="Per-medication adherence"
              className="rounded-2xl border border-slate-200 bg-white p-4"
            >
              <h2 className="text-sm font-bold text-slate-900">
                30-day adherence by medication
              </h2>
              <ul className="mt-2 space-y-3">
                {data.summaries.map((summary) => (
                  <li
                    key={summary.id}
                    data-testid={`adherence-summary-${summary.id}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="min-w-0 break-words text-sm font-semibold text-slate-900">
                        {summary.name}
                      </span>
                      <span
                        data-testid="adherence-summary-percent"
                        className="text-sm font-bold text-slate-900"
                      >
                        {summary.percent}%
                      </span>
                    </div>
                    <div
                      aria-hidden="true"
                      className="adherence-progress mt-1.5 h-2.5 w-full overflow-hidden rounded-full"
                    >
                      <span
                        className="block h-full rounded-full"
                        style={{
                          width: `${Math.min(100, Math.max(0, summary.percent))}%`,
                        }}
                      />
                    </div>
                    <p className="mt-1 text-xs text-slate-600">
                      {summary.taken} taken · {summary.skipped} skipped of{" "}
                      {summary.expected} day{summary.expected === 1 ? "" : "s"}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          </>
        )
      ) : null}
    </div>
  );
}
