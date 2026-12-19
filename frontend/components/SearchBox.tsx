"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";

export default function SearchBox() {
  const router = useRouter();
  const [value, setValue] = useState("");

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const q = value.trim();
    if (!q) return;
    router.push(`/search?q=${encodeURIComponent(q)}`);
  };

  return (
    <form role="search" onSubmit={submit} className="flex shrink-0 items-center gap-1">
      <label htmlFor="header-search" className="sr-only">
        Search notes
      </label>
      <input
        id="header-search"
        type="search"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Search notes…"
        autoComplete="off"
        className="w-32 rounded-lg border border-slate-300 px-2 py-1 text-xs outline-none focus:border-slate-900 sm:w-44 sm:text-sm"
      />
      <button
        type="submit"
        className="min-h-9 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-800 hover:bg-slate-50"
      >
        Search
      </button>
    </form>
  );
}
