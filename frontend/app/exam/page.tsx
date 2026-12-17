import { Suspense } from "react";
import ExamRoom from "@/components/ExamRoom";

export const metadata = {
  title: "Exam Room Mode — HealthVault",
};

export default function ExamPage() {
  return (
    <Suspense
      fallback={
        <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600">
          Loading report…
        </div>
      }
    >
      <ExamRoom />
    </Suspense>
  );
}
