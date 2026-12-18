"use client";

/**
 * Hub token entry (header). Paste the HEALTHVAULT_TOKEN from the Hub's
 * .env once per browser; it is stored in localStorage only and sent as a
 * header — never baked into the build. No token is needed when the UI and
 * Hub are on the same machine and the Hub has no token configured
 * (loopback-only mode).
 */
import { useEffect, useState } from "react";
import { getHubToken, setHubToken } from "@/lib/api";

export default function HubToken() {
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    setSaved(getHubToken().length > 0);
  }, []);

  const save = () => {
    setHubToken(value);
    setSaved(value.trim().length > 0);
    setValue("");
    setOpen(false);
    // Reload so every view refetches with the new token.
    window.location.reload();
  };

  const clear = () => {
    setHubToken("");
    setSaved(false);
    setValue("");
    setOpen(false);
    window.location.reload();
  };

  if (!open) {
    return (
      <button
        type="button"
        aria-expanded={false}
        aria-label={saved ? "Hub token saved. Change Hub token" : "Set Hub token"}
        onClick={() => setOpen(true)}
        className="shrink-0 rounded-full border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        title="Set the HealthVault Hub token (HEALTHVAULT_TOKEN) for this browser"
      >
        {saved ? "Hub token ✓" : "Set Hub token"}
      </button>
    );
  }

  return (
    <span className="flex shrink-0 items-center gap-1">
      <label htmlFor="hub-token-input" className="sr-only">
        Hub token
      </label>
      <input
        id="hub-token-input"
        type="password"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") save();
          if (e.key === "Escape") setOpen(false);
        }}
        placeholder="Paste Hub token"
        autoComplete="off"
        className="w-36 rounded-lg border border-slate-300 px-2 py-1 text-xs outline-none focus:border-slate-900"
      />
      <button
        type="button"
        aria-label="Save Hub token"
        onClick={save}
        className="rounded-lg bg-slate-900 px-2 py-1 text-xs font-semibold text-white hover:bg-slate-700"
      >
        Save
      </button>
      {saved ? (
        <button
          type="button"
          aria-label="Clear saved Hub token"
          onClick={clear}
          className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          Clear
        </button>
      ) : null}
    </span>
  );
}
