"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  useEdgesState,
  useNodesState,
} from "@xyflow/react";
import type { Edge, Node, NodeProps, NodeTypes } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { apiGet, apiPost, errorMessage } from "@/lib/api";
import { currentResolvedTheme, subscribeResolvedTheme, type ResolvedTheme } from "@/lib/theme";
import type { GraphEdge, GraphNode, GraphResponse } from "@/lib/types";
import NodeDrawer from "./NodeDrawer";

type HealthNodeData = { node: GraphNode };
type HealthNodeType = Node<HealthNodeData, "health">;

const TYPE_ORDER = ["symptom", "medication", "provider", "research", "media"];

function edgeColor(type: string, theme: ResolvedTheme): string {
  switch (type) {
    case "temporal":
      return theme === "dark" ? "#fb923c" : "#f97316";
    case "semantic":
      return theme === "dark" ? "#a78bfa" : "#8b5cf6";
    case "media":
      return theme === "dark" ? "#fbbf24" : "#f59e0b";
    default:
      return theme === "dark" ? "#94a3b8" : "#64748b";
  }
}

function HealthNode({ data }: NodeProps<HealthNodeType>) {
  const g = data.node;
  return (
    <div
      className="health-node rounded-xl border-2 px-3 py-2 shadow-sm"
      data-node-type={g.type}
    >
      <Handle type="target" position={Position.Top} style={{ width: 6, height: 6 }} />
      <div className="text-[10px] font-bold uppercase tracking-wider opacity-70">{g.type}</div>
      <div className="mt-0.5 break-words text-sm font-semibold leading-snug">{g.label}</div>
      <Handle type="source" position={Position.Bottom} style={{ width: 6, height: 6 }} />
    </div>
  );
}

const nodeTypes = { health: HealthNode } as unknown as NodeTypes;

function clusterGraph(
  graph: GraphResponse,
  theme: ResolvedTheme,
): { nodes: HealthNodeType[]; edges: Edge[] } {
  const groups = new Map<string, GraphNode[]>();
  for (const n of graph.nodes) {
    const list = groups.get(n.type) ?? [];
    list.push(n);
    groups.set(n.type, list);
  }
  const types = Array.from(groups.keys()).sort((a, b) => {
    const ia = TYPE_ORDER.indexOf(a);
    const ib = TYPE_ORDER.indexOf(b);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib) || a.localeCompare(b);
  });

  const nodes: HealthNodeType[] = [];
  const clusterRadius = types.length > 1 ? 560 : 0;

  types.forEach((type, ci) => {
    const list = groups.get(type) ?? [];
    const angle = types.length > 1 ? -Math.PI / 2 + (2 * Math.PI * ci) / types.length : 0;
    const cx = Math.cos(angle) * clusterRadius;
    const cy = Math.sin(angle) * clusterRadius;
    const cols = Math.max(1, Math.ceil(Math.sqrt(list.length)));
    const rows = Math.max(1, Math.ceil(list.length / cols));
    const sx = 230;
    const sy = 110;

    list.forEach((n, i) => {
      const r = Math.floor(i / cols);
      const c = i % cols;
      const rowCount = r === rows - 1 ? list.length - r * cols : cols;
      const x = cx + (c - (rowCount - 1) / 2) * sx;
      const y = cy + (r - (rows - 1) / 2) * sy;
      nodes.push({
        id: n.id,
        type: "health",
        position: { x, y },
        data: { node: n },
        ariaLabel: `${n.type}: ${n.label}. Activate to open details.`,
      });
    });
  });

  const ids = new Set(graph.nodes.map((n) => n.id));
  const edges: Edge[] = graph.edges
    .filter((e) => ids.has(e.source) && ids.has(e.target))
    .map((e: GraphEdge, i: number): Edge => {
      const stroke = edgeColor(e.type, theme);
      const label = e.label && e.label.length > 46 ? `${e.label.slice(0, 44)}…` : e.label;
      return {
        id: `e-${i}-${e.source}-${e.target}-${e.type}`,
        source: e.source,
        target: e.target,
        label: label || undefined,
        animated: e.type === "semantic",
        style: {
          stroke,
          strokeWidth: 1.8,
          strokeDasharray: e.type === "semantic" ? "6 4" : e.type === "temporal" ? "2 3" : undefined,
        },
        labelStyle: { fontSize: 9, fill: theme === "dark" ? "#cbd5e1" : "#334155" },
        labelBgStyle: { fill: theme === "dark" ? "#1e293b" : "#ffffff", fillOpacity: 0.85 },
        markerEnd: { type: MarkerType.ArrowClosed, color: stroke, width: 14, height: 14 },
      };
    });

  return { nodes, edges };
}

export default function MindMap() {
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [rebuilding, setRebuilding] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [nodes, setNodes, onNodesChange] = useNodesState<HealthNodeType>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>("light");

  useEffect(() => {
    setResolvedTheme(currentResolvedTheme());
    return subscribeResolvedTheme(setResolvedTheme);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiGet<GraphResponse>("/api/graph");
      setGraph(data);
      setStatus(
        `Graph loaded: ${data.nodes.length} node${data.nodes.length === 1 ? "" : "s"}, ${data.edges.length} links.`,
      );
      const layout = clusterGraph(data, currentResolvedTheme());
      setNodes(layout.nodes);
      setEdges(layout.edges);
    } catch (err) {
      setError(errorMessage(err));
      setGraph(null);
      setNodes([]);
      setEdges([]);
    } finally {
      setLoading(false);
    }
  }, [setNodes, setEdges]);

  useEffect(() => {
    void load();
  }, [load]);

  // Re-color edges for the theme without moving the laid-out nodes.
  useEffect(() => {
    if (!graph) return;
    setEdges(clusterGraph(graph, resolvedTheme).edges);
  }, [graph, resolvedTheme, setEdges]);

  // Search results link here as /?node=<id>; open that node's drawer.
  useEffect(() => {
    const nodeParam = new URLSearchParams(window.location.search).get("node");
    if (nodeParam) setSelectedId(nodeParam);
  }, []);

  const rebuild = useCallback(async () => {
    setRebuilding(true);
    setError(null);
    setStatus("Rebuilding graph…");
    try {
      await apiPost<{ status: string }>("/api/graph/rebuild", {});
      await load();
      setStatus("Graph rebuilt.");
    } catch (err) {
      setError(errorMessage(err));
      setStatus("Graph rebuild failed.");
    } finally {
      setRebuilding(false);
    }
  }, [load]);

  const onNodeClick = useCallback((_event: unknown, node: Node) => {
    setSelectedId(node.id);
  }, []);

  const counts = graph?.counts;
  const isEmpty = !loading && !error && nodes.length === 0;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => void rebuild()}
          disabled={rebuilding || loading}
          className="min-h-11 rounded-xl bg-slate-900 px-4 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
        >
          {rebuilding ? "Rebuilding index…" : "Rebuild graph"}
        </button>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading || rebuilding}
          className="min-h-11 rounded-xl border border-slate-300 bg-white px-4 text-sm font-semibold text-slate-800 hover:bg-slate-50 disabled:opacity-50"
        >
          Refresh
        </button>
        {counts ? (
          <span className="text-xs text-slate-600">
            {counts.nodes} nodes · {counts.edges} links
            {counts.by_edge_type.temporal ? ` · ${counts.by_edge_type.temporal} timing links` : ""}
            {counts.by_edge_type.semantic ? ` · ${counts.by_edge_type.semantic} similarity links` : ""}
          </span>
        ) : null}
      </div>

      <p className="text-xs text-slate-600">
        {graph?.generated_at
          ? `Graph generated ${graph.generated_at.slice(0, 16).replace("T", " ")}. `
          : ""}
        {graph?.stale
          ? "New entries are waiting to be linked — rebuild to include them. "
          : "Graph updates automatically after new entries (debounced rebuild); "}
        use <strong>Rebuild graph</strong> to force it now.
      </p>

      <div aria-live="polite" className="text-xs text-slate-600">
        {status ? <p>{status}</p> : null}
        {loading ? <p>Loading graph…</p> : null}
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
        {Object.entries({
          symptom: "Symptoms",
          medication: "Medications",
          research: "Research",
          media: "Photos",
          provider: "Providers",
        }).map(([type, label]) => (
          <span key={type} className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="health-swatch inline-block h-3 w-3 rounded-full border-2"
              data-node-type={type}
            />
            {label}
          </span>
        ))}
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className="inline-block h-0.5 w-5 bg-orange-500" /> within 72h of med change
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className="inline-block h-0.5 w-5 border-t-2 border-dashed border-violet-500" /> similarity
        </span>
      </div>

      <div aria-live="polite">
        {error ? (
          <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">
            {error}
          </div>
        ) : null}
      </div>

      <div className="relative h-[72vh] min-h-[420px] w-full overflow-hidden rounded-2xl border border-slate-200 bg-white">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onNodeClick={onNodeClick}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.2 }}
          minZoom={0.08}
          maxZoom={2}
          nodesConnectable={false}
          proOptions={{ hideAttribution: true }}
          className="h-full w-full"
        >
          <Background gap={24} color={resolvedTheme === "dark" ? "#334155" : "#e2e8f0"} />
          <Controls showInteractive={false} />
        </ReactFlow>

        {loading ? (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-white/70 text-sm font-medium text-slate-600">
            Loading graph…
          </div>
        ) : null}

        {isEmpty ? (
          <div className="absolute inset-0 flex items-center justify-center p-6">
            <div className="max-w-md rounded-2xl border border-slate-200 bg-white/95 p-5 text-center shadow-sm">
              <p className="text-base font-semibold">Nothing indexed yet</p>
              <p className="mt-1 text-sm text-slate-600">
                Log a symptom in Quick Log, save research, or drop a note into{" "}
                <code>HealthVault/00_Inbox/</code> — then tap <strong>Rebuild graph</strong>.
              </p>
            </div>
          </div>
        ) : null}
      </div>

      <NodeDrawer nodeId={selectedId} onClose={() => setSelectedId(null)} onSelect={setSelectedId} />
    </div>
  );
}
