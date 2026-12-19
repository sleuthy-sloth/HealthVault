"use client";

import {
  DEFAULT_TEXT_SIZE_INDEX,
  TEXT_SIZE_SCALES,
  textSizePercent,
} from "@/lib/readingPrefs";

interface Props {
  textSizeIndex: number;
  highContrast: boolean;
  onChangeTextSize: (index: number) => void;
  onToggleHighContrast: () => void;
}

/** Touch-friendly A− / A / A+ text-size scale + high-contrast toggle. */
export default function ReadingControls({
  textSizeIndex,
  highContrast,
  onChangeTextSize,
  onToggleHighContrast,
}: Props) {
  const percent = textSizePercent(textSizeIndex);
  const atMin = textSizeIndex <= 0;
  const atMax = textSizeIndex >= TEXT_SIZE_SCALES.length - 1;

  return (
    <div className="flex flex-wrap items-center gap-1">
      <div role="group" aria-label="Text size" className="flex items-center gap-1">
        <button
          type="button"
          aria-label="Decrease text size"
          title="Decrease text size"
          onClick={() => onChangeTextSize(textSizeIndex - 1)}
          disabled={atMin}
          className="inline-flex h-11 min-w-11 items-center justify-center rounded-xl border border-slate-300 bg-white px-2 text-sm font-bold text-slate-800 hover:bg-slate-50 disabled:opacity-40"
        >
          A−
        </button>
        <button
          type="button"
          aria-label="Reset text size to 100%"
          title="Reset text size to 100%"
          onClick={() => onChangeTextSize(DEFAULT_TEXT_SIZE_INDEX)}
          className="inline-flex h-11 min-w-11 items-center justify-center rounded-xl border border-slate-300 bg-white px-2 text-sm font-bold text-slate-800 hover:bg-slate-50"
        >
          A
        </button>
        <button
          type="button"
          aria-label="Increase text size"
          title="Increase text size"
          onClick={() => onChangeTextSize(textSizeIndex + 1)}
          disabled={atMax}
          className="inline-flex h-11 min-w-11 items-center justify-center rounded-xl border border-slate-300 bg-white px-2 text-sm font-bold text-slate-800 hover:bg-slate-50 disabled:opacity-40"
        >
          A+
        </button>
        <span
          aria-live="polite"
          title={`Text size ${percent}% (step ${textSizeIndex + 1} of ${TEXT_SIZE_SCALES.length})`}
          className="inline-flex h-11 min-w-[3.5rem] items-center justify-center text-xs font-semibold text-slate-700"
        >
          {percent}%
        </span>
      </div>
      <button
        type="button"
        aria-label="High contrast mode"
        aria-pressed={highContrast}
        onClick={onToggleHighContrast}
        className={`inline-flex h-11 items-center rounded-xl border px-3 text-sm font-semibold ${
          highContrast
            ? "border-black bg-black text-white hover:bg-slate-800"
            : "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"
        }`}
      >
        {highContrast ? "High contrast: on" : "High contrast: off"}
      </button>
    </div>
  );
}
