import MindMap from "@/components/MindMap";

export default function HomePage() {
  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Mind Map Explorer</h1>
        <p className="mt-1 text-sm text-slate-600">
          Everything in your vault, linked by what you wrote, by timing, and by similarity. Tap a node for the
          note, photos, and why it&apos;s relevant.
        </p>
      </div>
      <MindMap />
    </div>
  );
}
