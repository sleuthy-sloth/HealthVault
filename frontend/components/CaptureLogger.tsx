"use client";

import { useState } from "react";
import CorrectionEditor from "@/components/CorrectionEditor";
import VoiceRecorder from "@/components/VoiceRecorder";
import { apiPost, apiUpload, errorMessage } from "@/lib/api";
import type { IngestResult } from "@/lib/types";

type Mode = "text" | "voice" | "photo" | "research";

interface ResearchResult {
  kind: string;
  created: { id: string; url: string; title: string; path: string }[];
  skipped: string[];
}

type AnyResult = IngestResult | ResearchResult | null;

function isResearch(r: AnyResult): r is ResearchResult {
  return Boolean(r && "created" in r && Array.isArray((r as ResearchResult).created));
}

const MODES: { id: Mode; label: string; hint: string }[] = [
  { id: "text", label: "Type it", hint: "Write it however it comes out — no forms, no checkboxes." },
  { id: "voice", label: "Voice memo", hint: "Record here or pick an audio memo; it is transcribed locally on the Hub." },
  { id: "photo", label: "Photo", hint: "Attach a symptom/body photo; it is described locally on the Hub." },
  { id: "research", label: "Research link", hint: "Paste one or more URLs to save into 04_Research/." },
];

export default function CaptureLogger() {
  const [mode, setMode] = useState<Mode>("text");
  const [text, setText] = useState("");
  const [note, setNote] = useState("");
  const [urls, setUrls] = useState("");
  const [files, setFiles] = useState<FileList | null>(null);
  const [recording, setRecording] = useState<File | null>(null);
  const [recorderClear, setRecorderClear] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AnyResult>(null);
  const [fileKey, setFileKey] = useState(0);

  const reset = () => {
    setError(null);
    setResult(null);
  };

  const switchMode = (next: Mode) => {
    setMode(next);
    reset();
    setFiles(null);
    setRecording(null);
    setRecorderClear((k) => k + 1);
    setFileKey((k) => k + 1);
  };

  const submit = async () => {
    reset();
    setBusy(true);
    try {
      if (mode === "text") {
        if (!text.trim()) throw new Error("Write a quick description first.");
        const res = await apiPost<IngestResult>("/api/ingest/text", { text: text.trim() });
        setResult(res);
        setText("");
      } else if (mode === "voice" || mode === "photo") {
        // A fresh in-browser recording wins over a picked file.
        const file = mode === "voice" && recording ? recording : files && files[0];
        if (!file) throw new Error(mode === "voice" ? "Record or choose an audio file first." : "Choose a photo first.");
        const form = new FormData();
        form.append("file", file);
        form.append("note", note.trim());
        const res = await apiUpload<IngestResult>(`/api/ingest/${mode}`, form);
        setResult(res);
        setFiles(null);
        setRecording(null);
        setRecorderClear((k) => k + 1);
        setFileKey((k) => k + 1);
        setNote("");
      } else {
        const list = urls
          .split(/\s+/)
          .map((u) => u.trim())
          .filter((u) => /^https?:\/\//i.test(u));
        if (list.length === 0) throw new Error("Paste at least one http(s) link.");
        const res = await apiPost<ResearchResult>("/api/ingest/research", {
          urls: list,
          source: "quick-log",
        });
        setResult(res);
        setUrls("");
      }
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const active = MODES.find((m) => m.id === mode)!;

  return (
    <div className="space-y-3">
      <div role="group" aria-label="How to log" className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {MODES.map((m) => (
          <button
            key={m.id}
            type="button"
            aria-pressed={mode === m.id}
            onClick={() => switchMode(m.id)}
            className={`min-h-12 rounded-xl border px-3 text-sm font-semibold ${
              mode === m.id
                ? "border-slate-900 bg-slate-900 text-white"
                : "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"
            }`}
          >
            {m.label}
          </button>
        ))}
      </div>

      <div className="rounded-2xl border border-slate-200 bg-white p-4">
        <p className="mb-3 text-sm text-slate-600">{active.hint}</p>

        {mode === "text" ? (
          <div>
            <label htmlFor="quick-log-text" className="mb-1 block text-sm font-medium text-slate-800">
              What&apos;s going on?
            </label>
            <textarea
              id="quick-log-text"
              value={text}
              onChange={(e) => setText(e.target.value)}
              rows={5}
              placeholder='e.g. "I feel weird and dizzy when I stand up, and my left hand is tingling."'
              className="w-full rounded-xl border border-slate-300 p-3 text-base leading-relaxed outline-none focus:border-slate-900"
            />
          </div>
        ) : null}

        {mode === "voice" || mode === "photo" ? (
          <div className="space-y-3">
            {mode === "voice" ? (
              <VoiceRecorder
                onRecording={setRecording}
                disabled={busy}
                clearSignal={recorderClear}
              />
            ) : null}
            <div>
              <label htmlFor="quick-log-file" className="mb-1 block text-sm font-medium text-slate-800">
                {mode === "voice"
                  ? recording
                    ? "…or pick a different audio file instead"
                    : "…or pick an audio file"
                  : "Photo"}
              </label>
              <input
                id="quick-log-file"
                key={fileKey}
                type="file"
                accept={mode === "voice" ? "audio/*" : "image/*"}
                capture={mode === "photo" ? "environment" : undefined}
                onChange={(e) => setFiles(e.target.files)}
                className="block w-full rounded-xl border border-slate-300 p-2.5 text-sm"
              />
              {mode === "voice" && recording && !(files && files[0]) ? (
                <p className="mt-1 text-xs text-slate-600">
                  Your recording above will be saved — no file needed.
                </p>
              ) : null}
            </div>
            <div>
              <label htmlFor="quick-log-note" className="mb-1 block text-sm font-medium text-slate-800">
                Optional context
              </label>
              <input
                id="quick-log-note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder={mode === "voice" ? "e.g. after lunch" : "What/where it is"}
                className="w-full rounded-xl border border-slate-300 p-3 text-base outline-none focus:border-slate-900"
              />
            </div>
          </div>
        ) : null}

        {mode === "research" ? (
          <div>
            <label htmlFor="quick-log-urls" className="mb-1 block text-sm font-medium text-slate-800">
              Research links, one per line
            </label>
            <textarea
              id="quick-log-urls"
              value={urls}
              onChange={(e) => setUrls(e.target.value)}
              rows={4}
              placeholder={"https://example.org/study-one\nhttps://example.org/study-two"}
              className="w-full rounded-xl border border-slate-300 p-3 font-mono text-sm outline-none focus:border-slate-900"
            />
          </div>
        ) : null}

        <button
          type="button"
          onClick={() => void submit()}
          disabled={busy}
          className="mt-3 min-h-12 w-full rounded-xl bg-slate-900 px-4 text-base font-semibold text-white hover:bg-slate-700 disabled:opacity-50 sm:w-auto sm:px-8"
        >
          {busy
            ? mode === "voice"
              ? "Transcribing & structuring…"
              : "Working locally…"
            : mode === "research"
              ? "Save research"
              : "Save symptom note"}
        </button>
        <div aria-live="polite">
          {busy ? (
            <p className="mt-2 text-sm text-slate-600">
              {mode === "voice" ? "Transcribing and structuring your memo…" : "Saving…"}
            </p>
          ) : null}
        </div>
      </div>

      <div aria-live="polite">
        {error ? (
          <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</div>
        ) : null}
      </div>

      {isResearch(result) ? (
        <div aria-live="polite" className="rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm">
          <p className="font-semibold text-emerald-900">
            Saved {result.created.length} research note{result.created.length === 1 ? "" : "s"}
            {result.skipped.length ? ` · ${result.skipped.length} already saved` : ""}
          </p>
          <ul className="mt-2 list-disc pl-5 text-emerald-900">
            {result.created.map((c) => (
              <li key={c.id} className="break-words">
                {c.title} — <span className="text-xs">{c.path}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-emerald-800">
            Rebuild the graph to link these to related symptoms by similarity.
          </p>
        </div>
      ) : null}

      {result && !isResearch(result) ? (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm">
          <div aria-live="polite">
          <p className="font-semibold text-emerald-900">Saved {result.kind} note</p>
          {result.summary ? <p className="mt-1 text-emerald-900">{result.summary}</p> : null}
          {result.transcript ? (
            <p className="mt-1 text-emerald-900">
              <span className="font-semibold">Transcript:</span> {result.transcript}
            </p>
          ) : null}
          {result.description ? (
            <p className="mt-1 text-emerald-900">
              <span className="font-semibold">Visual description:</span> {result.description}
            </p>
          ) : null}
          {result.dropped_terms && result.dropped_terms.length > 0 ? (
            <p className="mt-1 text-emerald-900">
              Not in the terminology reference, so not listed: {result.dropped_terms.join(", ")}.
            </p>
          ) : null}
          </div>
          {result.id ? (
            <CorrectionEditor
              key={result.id}
              noteId={result.id}
              initialSeverity={typeof result.severity === "number" ? result.severity : null}
              initialTerms={result.clinical_terms ?? []}
            />
          ) : (
            <>
              {typeof result.severity === "number" ? (
                <p className="mt-1 text-emerald-900">Severity: {result.severity}/10</p>
              ) : null}
              {result.clinical_terms && result.clinical_terms.length > 0 ? (
                <ul className="mt-2 list-disc pl-5 text-emerald-900">
                  {result.clinical_terms.map((t) => (
                    <li key={t.term}>
                      {t.term} {t.code_hint ? <span className="text-xs">({t.code_hint})</span> : null}
                    </li>
                  ))}
                </ul>
              ) : null}
            </>
          )}
          <p className="mt-2 text-xs text-emerald-800">
            {result.path} · {result.disclaimer ?? "Patient-reported summary reference — not a diagnosis."}
          </p>
        </div>
      ) : null}
    </div>
  );
}
