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
  /** Self-contained offline HTML copy in 06_Reports/ (inline CSS, no network). */
  html_path?: string | null;
  /** Count of linked photos embedded in the PDF/offline HTML. */
  embedded_images?: number | null;
  /** Count of linked photos skipped (size cap / unsupported format / missing). */
  embedded_skipped?: number | null;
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
  /** Self-contained offline HTML copy in 06_Reports/ (inline CSS, no network). */
  html_path?: string | null;
  /** Linked photos embedded as base64 data URIs in the PDF/offline HTML. */
  embedded_images?: number;
  skipped_images?: { filename?: string; reason: string }[];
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
  /** Self-contained offline HTML copy in 06_Reports/, if generated. */
  html_path?: string | null;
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

/**
 * GET/POST /api/auth/session — sign-in state. The browser authenticates with a
 * short-lived HttpOnly, SameSite=Strict session cookie; the Hub token itself
 * is never stored by the page.
 */
export interface AuthStatus {
  authenticated: boolean;
  method: "cookie" | "header" | "loopback" | null;
  token_configured: boolean;
  expired: boolean;
  /** loopback | not_loopback | header | cookie | missing | expired | invalid */
  reason: string | null;
  expires_at: string | null;
}

export interface SignInResponse {
  authenticated: boolean;
  method: "cookie" | "header" | "loopback" | null;
  token_configured: boolean;
  expired: boolean;
  reason?: string | null;
  expires_at: string | null;
}

/** GET /api/search?q=... — local vault text search with highlighted snippets. */
export interface SearchHighlight {
  start: number;
  end: number;
}

export interface SearchResult {
  id: string;
  type: "symptom" | "medication" | "provider" | "research" | string;
  title: string;
  path: string;
  snippet: string;
  highlights: SearchHighlight[];
}

export interface SearchResponse {
  query: string;
  terms: string[];
  total: number;
  truncated: boolean;
  counts: Record<string, number>;
  results: SearchResult[];
}

/** POST /api/calendar/import (ICS text) or /api/calendar/caldav/import. */
export interface CalendarImportResult {
  events: number;
  providers_updated: number;
  updated?: {
    path?: string;
    last_visit?: string | null;
    next_visit?: string | null;
  }[];
  skipped_ambiguous?: number;
  error?: string;
}

/** GET /api/timeline?months=3|6|12 — local vault timeline data. */
export interface TimelineEntry {
  id: string;
  type: "symptom" | "medication" | string;
  date: string;
  severity?: number | null;
  title: string;
  snippet: string;
  path: string;
}

export interface TimelineSeverityPoint {
  id: string;
  date: string;
  severity: number;
}

export interface TimelineMedMarker {
  id: string;
  date: string;
  label: string;
}

export interface TimelineResponse {
  months: number;
  start: string;
  end: string;
  symptom_count: number;
  medication_change_count: number;
  severity_points: TimelineSeverityPoint[];
  medication_markers: TimelineMedMarker[];
  entries: TimelineEntry[];
}

/** GET /api/card — local emergency wallet card data from the vault. */
export interface WalletCardMedication {
  id: string;
  name: string;
  dosage: string;
  frequency: string;
  edit_path: string;
}

export interface WalletCardContact {
  name: string;
  relation: string;
  phone: string;
  edit_path: string;
}

export interface WalletCardProvider {
  id: string;
  name: string;
  phone: string;
  edit_path: string;
}

export interface WalletCardResponse {
  generated_at: string;
  vault_name: string;
  medications: WalletCardMedication[];
  allergies: string[];
  emergency_contacts: WalletCardContact[];
  contacts_exists: boolean;
  contacts_path: string;
  providers: WalletCardProvider[];
  warnings: string[];
  disclaimer: string;
}

/** GET /api/adherence?period=week|month — local medication adherence data. */
export interface AdherenceMedication {
  id: string;
  name: string;
  dosage: string;
  frequency: string;
  time_of_day: string;
  today_status: "taken" | "skipped" | null;
  today_at: string | null;
  edit_path: string;
}

export interface AdherenceDay {
  date: string;
  status: string;
  taken: number;
  skipped: number;
  expected: number;
}

export interface AdherenceChartPoint {
  date: string;
  taken: number;
  expected: number;
  percent: number;
}

export interface AdherenceSummary {
  id: string;
  name: string;
  dosage: string;
  frequency: string;
  taken: number;
  skipped: number;
  expected: number;
  percent: number;
  edit_path: string;
}

export interface AdherenceResponse {
  generated_at: string;
  today: string;
  period: "week" | "month" | string;
  start: string;
  end: string;
  window_start: string;
  medications: AdherenceMedication[];
  days: AdherenceDay[];
  chart: AdherenceChartPoint[];
  summaries: AdherenceSummary[];
}
