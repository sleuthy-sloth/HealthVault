import TimelineView from "@/components/TimelineView";

export const metadata = {
  title: "Timeline — HealthVault",
};

export default function TimelinePage() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Symptom timeline</h1>
        <p className="mt-1 text-sm text-slate-600">
          Symptoms, severity and medication changes over the last 3, 6 or 12 months from
          your local vault.
        </p>
      </div>
      <TimelineView />
    </div>
  );
}
