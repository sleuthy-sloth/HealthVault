"use client";

/**
 * In-browser voice memo recording (MediaRecorder + getUserMedia).
 *
 * Codec reality: Chrome/Firefox record audio/webm (Opus); Safari/iOS records
 * audio/mp4 (AAC). We ask the browser what it supports, keep its native
 * container, and hand the parent a File whose extension and MIME type match
 * the actual bytes — the Hub accepts .webm/.mp4/.m4a/.ogg/.wav/.mp3 and
 * transcribes locally. No transcoding in the browser.
 *
 * When recording is unavailable (no MediaRecorder, no mic, permission
 * denied, non-secure context) this renders nothing usable and the parent's
 * file picker is the fallback; permission problems get a plain message.
 */
import { useEffect, useRef, useState } from "react";
import { beginIdleInhibit, endIdleInhibit } from "@/lib/idleLock";

const MIME_CANDIDATES = [
  "audio/mp4", // Safari / iOS
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/ogg",
];

function extensionFor(mimeType: string): string {
  const base = mimeType.split(";")[0].trim().toLowerCase();
  switch (base) {
    case "audio/mp4":
    case "audio/x-m4a":
      return "mp4";
    case "audio/webm":
      return "webm";
    case "audio/ogg":
      return "ogg";
    case "audio/mpeg":
      return "mp3";
    case "audio/wav":
    case "audio/x-wav":
      return "wav";
    case "audio/aac":
      return "aac";
    default:
      return "webm";
  }
}

function pickMimeType(): string {
  if (typeof MediaRecorder === "undefined") return "";
  for (const candidate of MIME_CANDIDATES) {
    try {
      if (MediaRecorder.isTypeSupported(candidate)) return candidate;
    } catch {
      /* keep trying */
    }
  }
  return ""; // let the browser choose its default
}

function fmtElapsed(totalSeconds: number): string {
  const m = Math.floor(totalSeconds / 60);
  const s = totalSeconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

type Phase = "idle" | "starting" | "recording" | "recorded";

export default function VoiceRecorder({
  onRecording,
  disabled,
  clearSignal,
}: {
  /** Called with the finished recording as an upload-ready File, or null when discarded. */
  onRecording: (file: File | null) => void;
  disabled?: boolean;
  /** Bump to clear a finished recording (e.g. after a successful save). */
  clearSignal: number;
}) {
  const [supported, setSupported] = useState<boolean | null>(null);
  const [phase, setPhase] = useState<Phase>("idle");
  const [elapsed, setElapsed] = useState(0);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const previewUrlRef = useRef<string | null>(null);
  const elapsedRef = useRef(0);
  const onRecordingRef = useRef(onRecording);
  onRecordingRef.current = onRecording;

  useEffect(() => {
    setSupported(
      typeof window !== "undefined" &&
        typeof MediaRecorder !== "undefined" &&
        Boolean(navigator.mediaDevices?.getUserMedia),
    );
  }, []);

  // Idle auto-lock must not interrupt an active recording (including the
  // microphone-permission "starting" step).
  useEffect(() => {
    if (phase !== "starting" && phase !== "recording") return;
    beginIdleInhibit();
    return () => endIdleInhibit();
  }, [phase]);

  const stopTracks = () => {
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
  };

  const clearPreview = () => {
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    previewUrlRef.current = null;
    setPreviewUrl(null);
  };

  // Parent asked to clear (after save / mode switch).
  const firstClear = useRef(true);
  useEffect(() => {
    if (firstClear.current) {
      firstClear.current = false;
      return;
    }
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.onstop = null;
      try {
        recorderRef.current.stop();
      } catch {
        /* already stopped */
      }
    }
    recorderRef.current = null;
    stopTracks();
    clearPreview();
    setPhase("idle");
    setElapsed(0);
    setMessage(null);
  }, [clearSignal]);

  // Stop the mic if the component unmounts mid-recording.
  useEffect(() => {
    return () => {
      if (recorderRef.current && recorderRef.current.state !== "inactive") {
        recorderRef.current.onstop = null;
        try {
          recorderRef.current.stop();
        } catch {
          /* already stopped */
        }
      }
      streamRef.current?.getTracks().forEach((t) => t.stop());
      if (timerRef.current) clearInterval(timerRef.current);
      if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    };
  }, []);

  const start = async () => {
    setMessage(null);
    // Re-recording replaces any previous take immediately, so a save
    // mid-recording can never upload the old one.
    clearPreview();
    onRecordingRef.current(null);
    setPhase("starting");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      setPhase("idle");
      const name = err instanceof DOMException ? err.name : "";
      if (name === "NotAllowedError" || name === "SecurityError") {
        setMessage(
          "Microphone permission was denied, so recording is off. Allow microphone access in your browser settings, or pick an audio file below instead.",
        );
      } else if (name === "NotFoundError" || name === "OverconstrainedError") {
        setMessage("No microphone was found on this device. Pick an audio file below instead.");
      } else {
        setMessage("Recording could not start on this device. Pick an audio file below instead.");
      }
      return;
    }
    streamRef.current = stream;
    chunksRef.current = [];
    const mimeType = pickMimeType();
    let recorder: MediaRecorder;
    try {
      recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    } catch {
      stopTracks();
      setPhase("idle");
      setMessage("Recording is not supported in this browser. Pick an audio file below instead.");
      return;
    }
    recorderRef.current = recorder;
    recorder.ondataavailable = (e) => {
      if (e.data && e.data.size > 0) chunksRef.current.push(e.data);
    };
    recorder.onstop = () => {
      stopTracks();
      const type = recorder.mimeType || mimeType || "audio/webm";
      const blob = new Blob(chunksRef.current, { type });
      chunksRef.current = [];
      if (blob.size === 0) {
        setPhase("idle");
        setMessage("That recording came out empty. Try again, or pick an audio file below.");
        return;
      }
      const ext = extensionFor(type);
      const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
      const file = new File([blob], `voice-memo-${stamp}.${ext}`, { type });
      clearPreview();
      const url = URL.createObjectURL(blob);
      previewUrlRef.current = url;
      setPreviewUrl(url);
      setPhase("recorded");
      setMessage(`Recording ready (${fmtElapsed(elapsedRef.current)}). Listen back, then save the symptom note.`);
      onRecordingRef.current(file);
    };
    recorder.start();
    setElapsed(0);
    elapsedRef.current = 0;
    setPhase("recording");
    setMessage("Recording… speak now, then tap Stop.");
    timerRef.current = setInterval(() => {
      elapsedRef.current += 1;
      setElapsed(elapsedRef.current);
    }, 1000);
  };

  const stop = () => {
    if (recorderRef.current && recorderRef.current.state !== "inactive") {
      recorderRef.current.stop(); // onstop builds the File and preview
    }
  };

  const discard = () => {
    clearPreview();
    setPhase("idle");
    setElapsed(0);
    elapsedRef.current = 0;
    setMessage("Recording discarded.");
    onRecordingRef.current(null);
  };

  if (supported === null) return null;

  if (!supported) {
    return (
      <p className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
        In-browser recording isn&apos;t available here (it needs a microphone and a secure
        connection). Pick an audio file below instead.
      </p>
    );
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
      <div className="flex flex-wrap items-center gap-2">
        {phase === "recording" ? (
          <button
            type="button"
            onClick={stop}
            className="min-h-11 rounded-xl bg-red-700 px-5 text-sm font-semibold text-white hover:bg-red-800"
          >
            ■ Stop recording
          </button>
        ) : (
          <button
            type="button"
            onClick={() => void start()}
            disabled={disabled || phase === "starting"}
            className="min-h-11 rounded-xl bg-slate-900 px-5 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
          >
            {phase === "starting"
              ? "Asking for microphone…"
              : phase === "recorded"
                ? "● Record again"
                : "● Record voice memo"}
          </button>
        )}
        {phase === "recording" ? (
          <span className="inline-flex items-center gap-2 text-sm font-semibold text-red-800">
            <span aria-hidden="true" className="inline-block h-2.5 w-2.5 animate-pulse rounded-full bg-red-600" />
            <span aria-label={`Recording, ${fmtElapsed(elapsed)} elapsed`}>{fmtElapsed(elapsed)}</span>
          </span>
        ) : null}
        {phase === "recorded" ? (
          <button
            type="button"
            onClick={discard}
            disabled={disabled}
            className="min-h-11 rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
          >
            Discard recording
          </button>
        ) : null}
      </div>

      {phase === "recorded" && previewUrl ? (
        <audio
          controls
          src={previewUrl}
          aria-label="Preview of your voice memo recording"
          className="mt-3 w-full"
        />
      ) : null}

      <div aria-live="polite">
        {message ? <p className="mt-2 text-sm text-slate-700">{message}</p> : null}
      </div>
    </div>
  );
}
