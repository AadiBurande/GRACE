/**
 * Fixture data — hand-written JSON for Phase 7A visual development.
 *
 * Represents a completed query with:
 * - 3 sub-questions (one escalated)
 * - Cascade nodes including a fork (escalation from vector → graph)
 * - All three evidence types (text_chunk, graph_relationship, chart)
 * - Note: fixture content is illustrative, not taken from a real filing
 * - One flagged claim (failed provenance validation)
 * - Complete final answer
 */

import type {
  SubQuestion,
  Claim,
  EscalationEvent,
  SourceReference,
  ToolHistoryEntry,
} from '../api/types';
import type { CascadeNode } from '../store/agentState';

// ── Sub-Questions ────────────────────────────────────────────────

export const fixtureSubQuestions: SubQuestion[] = [
  {
    id: 'SQ-001',
    question: 'What supply chain concentration risks does NVIDIA disclose in its 10-K filing?',
    preferred_tool: 'vector',
    dependencies: [],
    order: 0,
    status: 'completed',
    result: null,
  },
  {
    id: 'SQ-002',
    question: 'Which specific companies manufacture semiconductor wafers for NVIDIA?',
    preferred_tool: 'graph',
    dependencies: ['SQ-001'],
    order: 1,
    status: 'completed',
    result: null,
  },
  {
    id: 'SQ-003',
    question: 'How does NVIDIA describe the risk of relying on a limited number of foundry partners?',
    preferred_tool: 'vector',
    dependencies: ['SQ-001'],
    order: 2,
    status: 'completed',
    result: null,
  },
];

// ── Cascade Nodes (Trace Ledger) ─────────────────────────────────

export const fixtureCascadeNodes: CascadeNode[] = [
  {
    id: 'node-0',
    subQuestionId: 'SQ-001',
    tool: 'vector',
    confidence: 0.89,
    state: 'verified',
    justification: 'Retrieved relevant Item 1A risk factor text discussing supply chain dependencies.',
    latencyMs: 342,
    isEscalation: false,
  },
  {
    id: 'node-1',
    subQuestionId: 'SQ-002',
    tool: 'vector',
    confidence: 0.38,
    state: 'flagged',
    justification: 'Text mentions foundry partners but does not name specific companies.',
    latencyMs: 287,
    isEscalation: false,
  },
  {
    id: 'node-2',
    subQuestionId: 'SQ-002',
    tool: 'graph',
    confidence: 0.85,
    state: 'verified',
    justification: 'Graph traversal found SUPPLIES relationship linking TSMC to NVIDIA.',
    latencyMs: 156,
    isEscalation: true,
    fromTool: 'vector',
    escalationReason: 'Vector search returned generic text without naming specific suppliers.',
    oldConfidence: 0.38,
  },
  {
    id: 'node-3',
    subQuestionId: 'SQ-003',
    tool: 'vector',
    confidence: 0.92,
    state: 'verified',
    justification: 'Found direct language about concentration risk with limited foundry capacity.',
    latencyMs: 298,
    isEscalation: false,
  },
];

// ── Escalation Events ────────────────────────────────────────────

export const fixtureEscalations: EscalationEvent[] = [
  {
    event: 'tool_escalation',
    sub_question_id: 'SQ-002',
    from_tool: 'vector',
    to_tool: 'graph',
    old_confidence: 0.38,
    new_confidence: 0.85,
    reason: 'Vector search returned generic text without naming specific suppliers.',
    timestamp: '2026-09-26T10:23:47Z',
  },
];

// ── Tool History ─────────────────────────────────────────────────

export const fixtureToolHistory: ToolHistoryEntry[] = [
  { sub_question_id: 'SQ-001', tool: 'vector', latency_ms: 342, raw_confidence: 0.89 },
  { sub_question_id: 'SQ-002', tool: 'vector', latency_ms: 287, raw_confidence: 0.38 },
  { sub_question_id: 'SQ-002', tool: 'graph', latency_ms: 156, raw_confidence: 0.85 },
  { sub_question_id: 'SQ-003', tool: 'vector', latency_ms: 298, raw_confidence: 0.92 },
];

// ── Provenance Records ───────────────────────────────────────────

export const fixtureProvenanceRecords: SourceReference[] = [
  {
    source_id: 'SRC-001',
    sub_question_id: 'SQ-001',
    source_type: 'text_chunk',
    document_id: 'DOC-NVDA-10-K-2026',
    page: 27,
    chunk_id: 'CHK-NVDA-1A-042',
    filing_type: '10-K',
  },
  {
    source_id: 'SRC-002',
    sub_question_id: 'SQ-002',
    source_type: 'graph_relationship',
    document_id: 'DOC-NVDA-10-K-2026',
    page: 0,
    node_ids: ['TSMC', 'NVIDIA Corporation'],
    relationship: 'SUPPLIES',
    filing_type: '10-K',
  },
  {
    source_id: 'SRC-003',
    sub_question_id: 'SQ-003',
    source_type: 'text_chunk',
    document_id: 'DOC-NVDA-10-K-2026',
    page: 31,
    chunk_id: 'CHK-NVDA-1A-058',
    filing_type: '10-K',
  },
  {
    source_id: 'SRC-004',
    sub_question_id: 'SQ-003',
    source_type: 'chart',
    document_id: 'DOC-NVDA-10-K-2026',
    page: 44,
    asset_id: 'IMG-NVDA-REV-REGION',
    filing_type: '10-K',
  },
];

// ── Claims ───────────────────────────────────────────────────────

export const fixtureClaims: Claim[] = [
  {
    claim: 'NVIDIA disclosed significant supply chain concentration risk in its fiscal year 2026 10-K filing, noting that it relies on a limited number of third-party foundry partners to manufacture its semiconductor wafers.',
    source_ids: ['SRC-001'],
    evidence_ids: ['E1'],
    validated: true,
  },
  {
    claim: 'TSMC (Taiwan Semiconductor Manufacturing Company) is a primary foundry supplier for NVIDIA, providing advanced wafer fabrication services for its GPU and data center products.',
    source_ids: ['SRC-002'],
    evidence_ids: ['E2'],
    validated: true,
  },
  {
    claim: 'NVIDIA stated that any disruption at its foundry partners, including capacity constraints, natural disasters, or geopolitical events affecting Taiwan, could materially impact its ability to meet customer demand.',
    source_ids: ['SRC-003'],
    evidence_ids: ['E3'],
    validated: true,
  },
  {
    claim: 'A revenue-by-region chart in the same filing shows Taiwan-based customers among the largest billing locations for NVIDIA, reinforcing its geographic exposure.',
    source_ids: ['SRC-004'],
    evidence_ids: ['E4'],
    validated: true,
  },
  {
    claim: 'NVIDIA has begun diversifying its foundry partnerships to reduce single-point-of-failure risks in its manufacturing supply chain.',
    source_ids: [],
    evidence_ids: [],
    validated: false,
  },
];

// ── Fixture Evidence Text Snippets ───────────────────────────────

export const fixtureEvidenceText: Record<string, string> = {
  'SRC-001': `We rely on a limited number of third-party foundry partners, including TSMC, to manufacture our semiconductor wafers. Our dependence on a small number of foundry partners exposes us to risks including capacity constraints, quality issues, and supply disruptions that could materially impact our ability to deliver products to our customers.`,
  'SRC-003': `Any disruption at our foundry partners' facilities, whether caused by natural disasters, equipment failures, epidemics, geopolitical tensions, trade restrictions, or other events, could delay or halt our product shipments. Given the geographic concentration of advanced semiconductor manufacturing capability, particularly in Taiwan, these risks are heightened.`,
};

// ── Complete Fixture State ────────────────────────────────────────

export const fixtureQueryState = {
  queryId: 'Q-FIXTURE-001',
  userQuestion: 'What risk factors did NVIDIA disclose about supply chain concentration?',
  status: 'done' as const,
  subQuestions: fixtureSubQuestions,
  cascadeNodes: fixtureCascadeNodes,
  toolHistory: fixtureToolHistory,
  escalations: fixtureEscalations,
  confidenceScores: {
    'SQ-001': 0.89,
    'SQ-002': 0.85,
    'SQ-003': 0.92,
  } as Record<string, number>,
  claims: fixtureClaims,
  finalAnswer:
    'NVIDIA disclosed significant supply chain concentration risk in its fiscal year 2026 10-K filing, noting that it relies on a limited number of third-party foundry partners to manufacture its semiconductor wafers. [E1: DOC-NVDA-10-K-2026, Item 1A Risk Factors, p.27]\n\nTSMC (Taiwan Semiconductor Manufacturing Company) is a primary foundry supplier for NVIDIA, providing advanced wafer fabrication services for its GPU and data center products. [E2: DOC-NVDA-10-K-2026, Graph: TSMC → SUPPLIES → NVIDIA Corporation]\n\nNVIDIA stated that any disruption at its foundry partners, including capacity constraints, natural disasters, or geopolitical events affecting Taiwan, could materially impact its ability to meet customer demand. [E3: DOC-NVDA-10-K-2026, Item 1A Risk Factors, p.31]',
  provenanceRecords: fixtureProvenanceRecords,
};

// ── Demo Questions (from golden.jsonl) ───────────────────────────

export const demoQuestions = [
  {
    label: 'Supply chain risk',
    question: 'What risk factors did NVIDIA disclose about supply chain concentration?',
    icon: 'network' as const,
  },
  {
    label: 'Board overlap',
    question: 'Who serves on NVIDIA\'s board of directors?',
    icon: 'users' as const,
  },
  {
    label: 'Competitor analysis',
    question: 'Who are the primary competitors of NVIDIA?',
    icon: 'search' as const,
  },
  {
    label: 'Revenue metrics',
    question: 'What is NVIDIA\'s revenue for fiscal year 2024?',
    icon: 'trending-up' as const,
  },
  {
    label: 'Export controls',
    question: 'What export control risks does NVIDIA face?',
    icon: 'shield' as const,
  },
];
