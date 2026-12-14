// Margulan Assistant API v1 draft; types derived from openapi.yaml.
// Upload is multipart: use FormData with a File.

export type Category = "academic" | "procedures" | "financial" | "campus_life" | "mobility" | "contacts" | "other";

export type TemporalStatus = "unknown" | "verified_current" | "archived";

export type DocumentStatus = "uploaded" | "processing" | "embedding" | "indexing" | "ready" | "failed" | "deleting";

export interface Error {
  request_id: string;
  code: string;
  message: string;
  retryable: boolean;
}

export interface Document {
  id: string;
  title: string;
  format: "pdf" | "txt" | "md" | "html";
  category: Category;
  language: "ru" | "kk" | "en" | "mixed" | "unknown";
  source_url: string | null;
  share_original: boolean;
  version: string | null;
  valid_from: string | null;
  valid_until: string | null;
  temporal_status: TemporalStatus;
  temporal_checked_at: string | null;
  status: DocumentStatus;
  size_bytes: number;
  page_count: number | null;
  chunk_count: number;
  summary: string | null;
  error_code: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentList {
  items: Array<Document>;
  total: number;
}

export interface Upload {
  file: File;
  title: string;
  category: Category;
  source_url?: string;
  processing_authorized: true;
  share_original?: boolean;
  language?: "ru" | "kk" | "en" | "mixed" | "unknown";
  version?: string;
  valid_from?: string;
  valid_until?: string;
  temporal_status?: TemporalStatus;
  temporal_checked_at?: string;
}

export interface HistoryMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatRequest {
  question: string;
  history?: Array<HistoryMessage>;
  language?: "auto" | "ru" | "kk";
  include_debug?: boolean;
}

export interface Source {
  chunk_id: string;
  document_id: string;
  title: string;
  url: string;
  page_start: number | null;
  page_end: number | null;
  clause: string | null;
  text: string;
  score: number | null;
  temporal_status: TemporalStatus;
  version: string | null;
}

export interface Evidence {
  id: string;
  chunk_id: string;
  quote: string;
  char_start: number;
  char_end: number;
}

export interface Claim {
  id: string;
  text: string;
  evidence_ids: Array<string>;
}

export interface ActionStep {
  id: string;
  order: number;
  title: string;
  description: string;
  deadline: string | null;
  department: string | null;
  required_documents: Array<string>;
  conditions: Array<string>;
  evidence_ids: Array<string>;
}

export interface Candidate {
  chunk_id: string;
  document_id: string;
  score: number;
  selected: boolean;
  reason: "selected" | "below_threshold" | "duplicate" | "context_limit" | "budget_limit";
  rank: number;
}

export interface RetrievalTrace {
  search_query: string;
  candidate_top_k: number;
  context_top_k: number;
  threshold: number;
  candidates: Array<Candidate>;
  selected_chunk_ids: Array<string>;
  selected_context: Array<Source>;
}

export interface DebugTrace {
  retrieval: RetrievalTrace | null;
  analysis_status: "sufficient" | "partial" | "insufficient" | "needs_clarification" | "conflicting" | null;
  citation_checks_passed: boolean | null;
  semantic_check: "not_run" | "passed" | "failed";
  timings_ms: Record<string, number>;
  original_question?: string | null;
  supplemental_retrieval?: RetrievalTrace | null;
  gemini_http_attempts?: number | null;
}

export interface ChatResponse {
  request_id: string;
  status: "answered" | "partial_answer" | "clarification_required" | "insufficient_context" | "conflicting_sources";
  answer: string;
  claims: Array<Claim>;
  action_plan: Array<ActionStep>;
  evidence: Array<Evidence>;
  sources: Array<Source>;
  missing_information: Array<string>;
  clarification_question: string | null;
  debug: DebugTrace | null;
}

export interface SearchRequest {
  query: string;
  candidate_top_k?: number;
  context_top_k?: number;
  threshold?: number;
}

export interface SearchResponse {
  request_id: string;
  retrieval: RetrievalTrace;
  timings_ms: Record<string, number>;
}

export interface Health {
  status: "ok" | "degraded";
  sqlite: "ok" | "error";
  qdrant: "ok" | "error";
  gemini_configured: boolean;
  ready_documents: number;
}
