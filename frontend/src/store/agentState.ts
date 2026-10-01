/**
 * Agent State Store — Zustand store assembling stream events into running state.
 *
 * The single source of truth for the query on screen. useQueryStream
 * feeds it events (live SSE, or the polling fallback — same events,
 * de-duplicated by seq). TanStack Query handles one-off server reads
 * (sources, raw trace); this store handles the event stream.
 */

import { create } from 'zustand';
import type {
  AgentStreamEvent,
  CompanyResolution,
  SubQuestion,
  ToolHistoryEntry,
  EscalationEvent,
  Claim,
  ConfidenceState,
  QueryStatus,
  ToolName,
} from '../api/types';

// ── Cascade Node (Trace Ledger) ──────────────────────────────────

export interface CascadeNode {
  id: string;
  subQuestionId: string;
  tool: ToolName;
  confidence?: number;
  state: ConfidenceState | 'running' | 'pending';
  justification?: string;
  latencyMs?: number;
  rawConfidence?: number;
  sourceCount?: number;
  isEscalation: boolean;
  isSupplementary?: boolean;
  fromTool?: ToolName;
  escalationReason?: string;
  oldConfidence?: number;
}

/** How the page is receiving updates. */
export type ConnectionState = 'idle' | 'connecting' | 'streaming' | 'polling' | 'reconnecting' | 'closed';

// ── Store Shape ──────────────────────────────────────────────────

interface AgentStateStore {
  queryId: string | null;
  userQuestion: string;
  /** Set when the question named no company and the backend resolved (or couldn't resolve) one. */
  resolvedCompany: CompanyResolution | null;
  status: QueryStatus;
  error: string | null;

  subQuestions: SubQuestion[];
  cascadeNodes: CascadeNode[];
  toolHistory: ToolHistoryEntry[];
  escalations: EscalationEvent[];
  confidenceScores: Record<string, number>;
  /** Final confidence state per sub-question, as judged by the backend. */
  subQuestionStates: Record<string, ConfidenceState>;

  claims: Claim[];
  finalAnswer: string;

  /** Highest event seq applied — events at or below it are duplicates. */
  lastSeq: number;
  connection: ConnectionState;

  reset: () => void;
  startQuery: (queryId: string) => void;
  applyEvent: (event: AgentStreamEvent) => void;
  setError: (message: string) => void;
  setConnection: (connection: ConnectionState) => void;
}

const initialState = {
  queryId: null as string | null,
  userQuestion: '',
  resolvedCompany: null as CompanyResolution | null,
  status: 'pending' as QueryStatus,
  error: null as string | null,
  subQuestions: [] as SubQuestion[],
  cascadeNodes: [] as CascadeNode[],
  toolHistory: [] as ToolHistoryEntry[],
  escalations: [] as EscalationEvent[],
  confidenceScores: {} as Record<string, number>,
  subQuestionStates: {} as Record<string, ConfidenceState>,
  claims: [] as Claim[],
  finalAnswer: '',
  lastSeq: 0,
  connection: 'idle' as ConnectionState,
};

type StoreState = typeof initialState;

// ── Reducer helpers ──────────────────────────────────────────────

function lastIndexWhere<T>(items: T[], pred: (item: T) => boolean): number {
  for (let i = items.length - 1; i >= 0; i--) {
    if (pred(items[i])) return i;
  }
  return -1;
}

function updateAt<T>(items: T[], index: number, patch: Partial<T>): T[] {
  if (index < 0) return items;
  const next = items.slice();
  next[index] = { ...next[index], ...patch };
  return next;
}

function reduceEvent(s: StoreState, ev: AgentStreamEvent): Partial<StoreState> {
  switch (ev.type) {
    case 'status': {
      const patch: Partial<StoreState> = {};
      if (s.status !== 'done' && s.status !== 'error') patch.status = ev.status;
      if (ev.question) patch.userQuestion = ev.question;
      return patch;
    }

    case 'decomposition':
      return { subQuestions: ev.sub_questions };

    case 'entity_resolution': {
      const { type: _type, seq: _seq, ...resolution } = ev;
      return { resolvedCompany: resolution };
    }

    case 'sub_question_status': {
      const patch: Partial<StoreState> = {
        subQuestions: s.subQuestions.map((sq) =>
          sq.id === ev.sub_question_id ? { ...sq, status: ev.status } : sq,
        ),
      };
      if (ev.confidence !== undefined) {
        patch.confidenceScores = { ...s.confidenceScores, [ev.sub_question_id]: ev.confidence };
      }
      if (ev.state) {
        patch.subQuestionStates = { ...s.subQuestionStates, [ev.sub_question_id]: ev.state };
      }
      return patch;
    }

    case 'tool_call': {
      const nodes = s.cascadeNodes;
      if (ev.status === 'running') {
        // An escalation already opened the node for this tool — reuse it
        const last = nodes[lastIndexWhere(nodes, (n) => n.subQuestionId === ev.sub_question_id)];
        if (last?.isEscalation && last.state === 'running' && last.latencyMs === undefined && last.tool === ev.tool) {
          return {};
        }
        return {
          cascadeNodes: [
            ...nodes,
            {
              id: `node-${nodes.length}`,
              subQuestionId: ev.sub_question_id,
              tool: ev.tool,
              state: 'running',
              isEscalation: false,
              isSupplementary: ev.supplementary,
            },
          ],
        };
      }
      const idx = lastIndexWhere(
        nodes,
        (n) => n.subQuestionId === ev.sub_question_id && n.state === 'running',
      );
      if (ev.status === 'done') {
        return {
          cascadeNodes: updateAt(nodes, idx, {
            latencyMs: ev.latency_ms,
            rawConfidence: ev.raw_confidence,
            sourceCount: ev.source_count,
          }),
        };
      }
      // error
      return {
        cascadeNodes: updateAt(nodes, idx, {
          state: 'flagged',
          justification: `The ${ev.tool} tool failed: ${ev.message ?? 'unknown error'}`,
        }),
      };
    }

    case 'confidence': {
      const idx = lastIndexWhere(
        s.cascadeNodes,
        (n) => n.subQuestionId === ev.sub_question_id && n.state === 'running',
      );
      return {
        cascadeNodes: updateAt(s.cascadeNodes, idx, {
          confidence: ev.score,
          state: ev.state,
          justification: ev.justification,
        }),
      };
    }

    case 'escalation': {
      const { type: _type, seq: _seq, ...escalation } = ev;
      return {
        escalations: [...s.escalations, escalation],
        cascadeNodes: [
          ...s.cascadeNodes,
          {
            id: `node-${s.cascadeNodes.length}`,
            subQuestionId: ev.sub_question_id,
            tool: ev.to_tool as ToolName,
            state: 'running',
            isEscalation: true,
            fromTool: ev.from_tool as ToolName,
            escalationReason: ev.reason,
            oldConfidence: ev.old_confidence,
          },
        ],
      };
    }

    case 'claim':
      return { claims: [...s.claims, ev.claim] };

    case 'done':
      return { finalAnswer: ev.final_answer, claims: ev.claims, status: 'done' };

    case 'error':
      return { error: ev.message, status: 'error' };
  }
}

// ── Store ────────────────────────────────────────────────────────

export const useAgentStore = create<AgentStateStore>((set) => ({
  ...initialState,

  reset: () => set(initialState),

  startQuery: (queryId) =>
    set({
      ...initialState,
      queryId,
      connection: 'connecting',
    }),

  applyEvent: (event) =>
    set((s) => {
      if (event.seq !== undefined && event.seq <= s.lastSeq) return {};
      const patch = reduceEvent(s, event);
      return event.seq !== undefined ? { ...patch, lastSeq: event.seq } : patch;
    }),

  setError: (message) => set({ error: message, status: 'error' }),

  setConnection: (connection) => set({ connection }),
}));
