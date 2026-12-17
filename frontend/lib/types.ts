export type NodeType =
  | "symptom"
  | "medication"
  | "research"
  | "media"
  | "provider"
  | "body_system"
  | string;

export interface GraphNode {
  id: string;
  type: NodeType;
  label: string;
  path?: string;
  body?: string;
  meta?: Record<string, unknown>;
  updated_at?: string;
}

export type EdgeType = "explicit" | "temporal" | "semantic" | "media" | string;

export interface GraphEdge {
  source: string;
  target: string;
  type: EdgeType;
  label?: string;
  weight?: number;
}

export interface GraphResponse {
  nodes: GraphNode[];
  edges: GraphEdge[];
  counts?: {
    nodes: number;
    edges: number;
    by_type: Record<string, number>;
    by_edge_type: Record<string, number>;
  };
}

export interface RelatedEdge {
  source: string;
  target: string;
  type: EdgeType;
  label?: string;
  weight?: number;
  neighbor_id: string;
  neighbor_label: string | null;
}

export interface NodeDetail extends GraphNode {
  edges: RelatedEdge[];
  related: RelatedEdge[];
}

export interface Provider {
  id: string;
  name: string;
  specialty: string;
  last_visit: string | null;
  next_visit: string | null;
  focus_areas: string[];
  path: string;
  has_report: boolean;
}

export interface ReportSummary {
  markdown_path: string;
  pdf_path: string | null;
  provider: string;
  provider_id: string;
  generated: string | null;
  symptom_count: number | null;
  title: string;
  disclaimer: string;
}

export interface GeneratedReport {
  provider: { id: string; name: string };
  markdown_path: string;
  pdf_path: string | null;
  warning: string | null;
  symptom_count: number;
  generated: string;
  title: string;
  disclaimer: string;
}

export interface ReportContent {
  path: string;
  meta: Record<string, unknown>;
  markdown: string;
  pdf_path: string | null;
}

export interface IngestResult {
  kind: string;
  id: string;
  note: string;
  path: string;
  severity?: number | null;
  clinical_terms?: { term: string; code_hint?: string }[];
  summary?: string;
  clinical_source?: string;
  disclaimer?: string;
  transcript?: string;
  description?: string;
  media?: string;
}

export interface ClinicalTerm {
  term: string;
  code_hint?: string;
}
