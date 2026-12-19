import { Suspense } from "react";
import SearchResults from "@/components/SearchResults";

export const metadata = {
  title: "Search — HealthVault",
};

export default function SearchPage() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Search</h1>
        <p className="mt-1 text-sm text-slate-600">
          Search symptoms, medications, providers and research in your local vault. Every
          term must appear in the same note; matches show highlighted snippets and open in
          the Mind Map node drawer.
        </p>
      </div>
      <Suspense
        fallback={
          <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
            Loading search…
          </div>
        }
      >
        <SearchResults />
      </Suspense>
    </div>
  );
}
