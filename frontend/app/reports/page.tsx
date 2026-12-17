import ReportsView from "@/components/ReportsView";

export const metadata = {
  title: "Reports — HealthVault",
};

export default function ReportsPage() {
  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Provider Update Generator</h1>
        <p className="mt-1 text-sm text-slate-600">
          Build a concise, offline-ready update report for an upcoming appointment. Generated reports are saved
          to <code>06_Reports/</code> so Obsidian Sync delivers them to your iPad.
        </p>
      </div>
      <ReportsView />
    </div>
  );
}
