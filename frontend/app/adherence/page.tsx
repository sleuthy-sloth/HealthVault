import AdherenceView from "@/components/AdherenceView";

export const metadata = {
  title: "Medication adherence — HealthVault",
};

export default function AdherencePage() {
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Medication adherence</h1>
        <p className="mt-1 text-sm text-slate-600">
          Log today’s doses and review week, month and 30-day adherence from your
          local vault.
        </p>
      </div>
      <AdherenceView />
    </div>
  );
}
