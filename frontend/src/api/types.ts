/**
 * GRACE API Types — mirrors the backend's models and event contract.
 *
 * Reconciled against:
 *   - backend/app/models/retrieval.py (AgentState, SubQuestion, ToolResult, EscalationEvent)
 *   - backend/app/models/provenance.py (Claim)
 *   - backend/app/agents/events.py + orchestrator.py (live stream events)
 *   - backend/app/provenance/tracker.py (source records)
 *   - backend/app/api/routes_query.py (endpoints)
 */

// ── Tool & Status Enums ──────────────────────────────────────────

export type ToolName = 'graph' | 'vector' | 'vision';
export type ConfidenceState = 'verified' | 'escalate' | 'flagged';
export type QueryStatus =
  | 'pending'
  | 'queued'
  | 'fetching_schema'
  | 'decomposing'
  | 'executing'
  | 'synthesizing'
  | 'done'
  | 'error';
export type SubQuestionStatus = 'pending' | 'running' | 'completed' | 'failed';

// ── Sub-Question ─────────────────────────────────────────────────

export interface SubQuestion {
  id: string;
  question: string;
  preferred_tool: ToolName;
  dependencies: string[];
  order: number;
  status: SubQuestionStatus;
  result?: ToolResult | null;
}

// ── Sources (Evidence Drawer) ────────────────────────────────────

/**
 * One citable source. Live records come from GET /query/{id}/sources
 * (source_id = evidence ID like "E3"); fixture records use SRC-… IDs.
 */
export interface SourceReference {
  source_id: string;
  source_type: 'text_chunk' | 'graph_relationship' | 'chart';
  document_id: string;
  page: number;
  page_end?: number;
  filing_type?: string;
  section?: string;
  tool?: ToolName;
  /** Sub-question whose evidence this is (links a claim to its trace nodes). */
  sub_question_id?: string;
  // text_chunk
  chunk_id?: string | null;
  text?: string;
  similarity?: number;
  // graph_relationship
  node_ids?: string[] | null;
  relationship?: string | null;
  cypher?: string;
  rows?: Record<string, string>[];
  valid_from?: string | null;
  valid_to?: string | null;
  /** Set instead of valid_to for a company whose filings stop at a known event (e.g. a merger). */
  valid_through?: string | null;
  // chart
  asset_id?: string | null;
  image_url?: string | null;
}

export interface ToolResult {
  content: string;
  source_refs: SourceReference[];
  raw_confidence: number;
  latency_ms: number;
  tool_name: ToolName;
  metadata: Record<string, unknown>;
}

// ── Escalation ───────────────────────────────────────────────────

export interface EscalationEvent {
  event: string;
  sub_question_id: string;
  from_tool: string;
  to_tool: string;
  old_confidence: number;
  new_confidence: number;
  reason: string;
  timestamp: string;
  query_id?: string;
}

// ── Claims ───────────────────────────────────────────────────────

export interface Claim {
  claim: string;
  /** Human-readable citations from the backend, or SRC-… IDs in the fixture. */
  source_ids: string[];
  /** Evidence IDs (E1, E2, …) that resolve to source records. */
  evidence_ids?: string[];
  confidence?: number;
  /** Backend flag: citations resolve AND the cited text supports the claim. */
  verified?: boolean;
  /** Fixture flag (same meaning as verified). */
  validated?: boolean;
  /** Why the validator couldn't confirm the claim against its cited text. */
  validation_notes?: string[];
  /** Sub-question whose evidence produced the claim. */
  sub_question_id?: string;
}

/** A claim counts as sourced unless either flag says otherwise. */
export function isClaimVerified(claim: Claim): boolean {
  return claim.validated !== false && claim.verified !== false;
}

// ── Agent State (full query result) ──────────────────────────────

export interface ToolHistoryEntry {
  sub_question_id: string;
  tool: ToolName | string;
  latency_ms: number;
  raw_confidence?: number;
  question?: string;
  attempt?: number | string;
  status?: string;
  llm_confidence?: number;
  confidence_justification?: string;
  escalated_to?: string;
  source_refs_count?: number;
  error?: string;
}

export interface AgentState {
  query_id: string;
  user_question: string;
  graph_schema?: Record<string, unknown> | null;
  sub_questions: SubQuestion[];
  current_sub_question_id?: string | null;
  evidence: ToolResult[];
  tool_history: ToolHistoryEntry[];
  confidence_scores: Record<string, number>;
  escalation_events: EscalationEvent[];
  provenance_records: SourceReference[];
  final_answer: string;
  claims: Claim[];
  status: QueryStatus;
  error?: string | null;
  finished?: boolean;
}

// ── Live Stream Events (GET /query/{id}/stream, GET /query/{id}/events) ──

/** Which company a question that never names one was taken to be about. */
export interface CompanyResolution {
  /** null when the question was too ambiguous to resolve */
  ticker: string | null;
  name: string;
  candidates: string[];
  reason: string;
}

interface EventBase {
  /** Position in the run's event log; used to resume and de-duplicate. */
  seq?: number;
}

export type AgentStreamEvent = EventBase &
  (
    | { type: 'status'; status: QueryStatus; question?: string }
    | { type: 'decomposition'; sub_questions: SubQuestion[] }
    | ({ type: 'entity_resolution' } & CompanyResolution)
    | {
        type: 'sub_question_status';
        sub_question_id: string;
        status: SubQuestionStatus;
        confidence?: number;
        state?: ConfidenceState;
      }
    | {
        type: 'tool_call';
        sub_question_id: string;
        tool: ToolName;
        status: 'running' | 'done' | 'error';
        latency_ms?: number;
        raw_confidence?: number;
        source_count?: number;
        attempt?: number;
        supplementary?: boolean;
        message?: string;
      }
    | { type: 'confidence'; sub_question_id: string; score: number; state: ConfidenceState; justification: string }
    | ({ type: 'escalation' } & EscalationEvent)
    | { type: 'claim'; claim: Claim }
    | { type: 'done'; final_answer: string; claims: Claim[] }
    | { type: 'error'; message: string }
  );

// ── API Request/Response ─────────────────────────────────────────

export interface QueryRequest {
  question: string;
}

export interface QuerySubmitResponse {
  query_id: string;
  status: QueryStatus;
  stream_url: string;
}

export interface QueryEventsResponse {
  query_id: string;
  status: QueryStatus;
  finished: boolean;
  events: AgentStreamEvent[];
}

export interface QueryTraceResponse {
  query_id: string;
  user_question: string;
  status: string;
  graph_schema_summary: {
    node_labels: string[];
    relationship_types: string[];
    connection_patterns_count: number;
  };
  decomposition: Array<{
    id: string;
    question: string;
    preferred_tool: ToolName;
    dependencies: string[];
    order: number;
    status: string;
  }>;
  tool_history: ToolHistoryEntry[];
  confidence_scores: Record<string, number>;
  escalation_events: EscalationEvent[];
  provenance_records_count: number;
  claims_count: number;
}

export interface QuerySourcesResponse {
  query_id: string;
  records: SourceReference[];
  claims: Claim[];
  total_sources: number;
}

// ── Documents ────────────────────────────────────────────────────

export interface DocumentSummary {
  document_id: string;
  company: string;
  ticker: string;
  filing_type: string;
  filing_date: string | null;
  fiscal_year: string;
  accession_number: string;
  source_url: string;
  ingested: boolean;
  in_graph: boolean;
  child_chunks: number | null;
  parent_chunks: number | null;
  visual_assets: number | null;
}

export interface DocumentDetail extends DocumentSummary {
  sections: string[];
  total_pages: number | null;
  assets: Array<{
    asset_id: string;
    asset_type: string;
    page_number: number;
    caption: string;
    image_url: string | null;
  }>;
}

// ── Health ────────────────────────────────────────────────────────

export interface HealthResponse {
  status: 'healthy' | 'degraded';
  timestamp: string;
  components: {
    api: { status: string };
    neo4j: { status: string; error?: string };
    chromadb: { status: string; error?: string };
    llm: { status: string; error?: string };
  };
}
