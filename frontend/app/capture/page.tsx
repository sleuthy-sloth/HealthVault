import CaptureLogger from "@/components/CaptureLogger";

export const metadata = {
  title: "Quick Log — HealthVault",
};

export default function CapturePage() {
  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Quick Brain-Dump Logger</h1>
        <p className="mt-1 text-sm text-slate-600">
          Write or say it however it comes out. HealthVault structures it into a symptom note with terminology
          references for you.
        </p>
      </div>
      <CaptureLogger />
    </div>
  );
}
