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
  /** Present only if the Hub sends them; the UI must not assume them. */
  generated_at?: string | null;
  stale?: boolean;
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
  dropped_terms?: string[];
}

export interface ClinicalTerm {
  term: string;
  code_hint?: string;
}

/**
 * PATCH /api/notes/{note_id} — patient correction of the extracted
 * severity / clinical terms. The Hub allowlist-filters clinical_terms and
 * reports any it dropped so the UI can say so instead of silently losing
 * what the patient typed.
 */
export interface NoteCorrectionRequest {
  severity: number | null;
  clinical_terms: string[];
}

export interface NoteCorrectionResponse {
  id: string;
  severity: number | null;
  /** Term strings, or term objects if the Hub includes code hints. */
  clinical_terms: (string | ClinicalTerm)[];
  dropped_terms: string[];
}
