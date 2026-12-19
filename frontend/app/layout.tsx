import type { Metadata, Viewport } from "next";
import Link from "next/link";
import HubToken from "@/components/HubToken";
import SearchBox from "@/components/SearchBox";
import "./globals.css";

export const metadata: Metadata = {
  title: "HealthVault",
  description: "Local-first personal health knowledge graph, symptom tracker & clinical advocacy companion.",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-paper text-ink antialiased">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-2 gap-y-1 px-3 py-2">
            <Link href="/" className="mr-2 text-base font-bold tracking-tight">
              HealthVault
            </Link>
            <nav aria-label="Primary" className="flex flex-1 flex-wrap items-center gap-1 text-sm font-medium">
              <Link
                href="/"
                className="rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-100"
              >
                Mind Map
              </Link>
              <Link
                href="/capture"
                className="rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-100"
              >
                Quick Log
              </Link>
              <Link
                href="/reports"
                className="rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-100"
              >
                Reports
              </Link>
              <Link
                href="/timeline"
                className="rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-100"
              >
                Timeline
              </Link>
              <Link
                href="/card"
                className="rounded-lg px-3 py-2 text-slate-700 hover:bg-slate-100"
              >
                Card
              </Link>
            </nav>
            <span className="hidden rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-800 lg:inline">
              Local-first
            </span>
            <SearchBox />
            <HubToken />
          </div>
        </header>
        <main className="mx-auto w-full max-w-7xl px-3 py-4 sm:px-5">{children}</main>
        <footer className="mx-auto max-w-7xl px-4 pb-8 pt-4 text-xs leading-relaxed text-slate-500">
          Patient-Reported Symptom Summary &amp; Clinical Terminology Reference — not a medical diagnosis.
        </footer>
      </body>
    </html>
  );
}
