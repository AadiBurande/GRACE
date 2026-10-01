import { beforeEach, describe, expect, it } from 'vitest';
import type { AgentStreamEvent, SubQuestion } from '../api/types';
import { useAgentStore } from './agentState';

const sq: SubQuestion = {
  id: 'SQ-1',
  question: 'Who competes with NVIDIA?',
  preferred_tool: 'vector',
  dependencies: [],
  order: 0,
  status: 'pending',
};

let seq = 0;
function apply(event: AgentStreamEvent) {
  useAgentStore.getState().applyEvent({ ...event, seq: ++seq } as AgentStreamEvent);
}
const state = () => useAgentStore.getState();

beforeEach(() => {
  seq = 0;
  useAgentStore.getState().startQuery('Q-test');
});

describe('agent store reducer', () => {
  it('records the question and status updates', () => {
    apply({ type: 'status', status: 'queued', question: 'Who competes with NVIDIA?' });
    apply({ type: 'status', status: 'decomposing' });
    expect(state().userQuestion).toBe('Who competes with NVIDIA?');
    expect(state().status).toBe('decomposing');
  });

  it('ignores events it has already applied (same or lower seq)', () => {
    useAgentStore.getState().applyEvent({ type: 'decomposition', sub_questions: [sq], seq: 5 });
    useAgentStore.getState().applyEvent({ type: 'claim', claim: { claim: 'dup', source_ids: [] }, seq: 5 });
    useAgentStore.getState().applyEvent({ type: 'claim', claim: { claim: 'old', source_ids: [] }, seq: 3 });
    expect(state().claims).toHaveLength(0);
    expect(state().lastSeq).toBe(5);
  });

  it('builds one node per tool call and fills it in as results arrive', () => {
    apply({ type: 'decomposition', sub_questions: [sq] });
    apply({ type: 'tool_call', sub_question_id: 'SQ-1', tool: 'vector', status: 'running' });
    expect(state().cascadeNodes).toHaveLength(1);
    expect(state().cascadeNodes[0].state).toBe('running');

    apply({ type: 'tool_call', sub_question_id: 'SQ-1', tool: 'vector', status: 'done', latency_ms: 812, raw_confidence: 0.7, source_count: 12 });
    apply({ type: 'confidence', sub_question_id: 'SQ-1', score: 0.82, state: 'verified', justification: 'Names rivals.' });
    const node = state().cascadeNodes[0];
    expect(node).toMatchObject({ latencyMs: 812, sourceCount: 12, confidence: 0.82, state: 'verified', justification: 'Names rivals.' });
  });

  it('forks on escalation and reuses the escalation node for the escalated tool call', () => {
    apply({ type: 'decomposition', sub_questions: [sq] });
    apply({ type: 'tool_call', sub_question_id: 'SQ-1', tool: 'vector', status: 'running' });
    apply({ type: 'confidence', sub_question_id: 'SQ-1', score: 0.4, state: 'escalate', justification: 'Too vague.' });
    apply({
      type: 'escalation', event: 'tool_escalation', sub_question_id: 'SQ-1', from_tool: 'vector', to_tool: 'graph',
      old_confidence: 0.4, new_confidence: 0, reason: 'Too vague.', timestamp: 't',
    });
    apply({ type: 'tool_call', sub_question_id: 'SQ-1', tool: 'graph', status: 'running' });

    const nodes = state().cascadeNodes;
    expect(nodes).toHaveLength(2); // no duplicate node for the escalated call
    expect(nodes[1]).toMatchObject({ isEscalation: true, fromTool: 'vector', tool: 'graph', oldConfidence: 0.4, state: 'running' });
    expect(state().escalations).toHaveLength(1);

    apply({ type: 'confidence', sub_question_id: 'SQ-1', score: 0.9, state: 'verified', justification: 'Graph names rivals.' });
    expect(state().cascadeNodes[0].confidence).toBe(0.4); // earlier node untouched
    expect(state().cascadeNodes[1].confidence).toBe(0.9);
  });

  it('flags a node when its tool fails', () => {
    apply({ type: 'tool_call', sub_question_id: 'SQ-1', tool: 'graph', status: 'running' });
    apply({ type: 'tool_call', sub_question_id: 'SQ-1', tool: 'graph', status: 'error', message: 'Neo4j down' });
    expect(state().cascadeNodes[0].state).toBe('flagged');
    expect(state().cascadeNodes[0].justification).toContain('Neo4j down');
  });

  it("stores the backend's final state for each sub-question", () => {
    apply({ type: 'decomposition', sub_questions: [sq] });
    apply({ type: 'sub_question_status', sub_question_id: 'SQ-1', status: 'completed', confidence: 0.65, state: 'escalate' });
    expect(state().subQuestions[0].status).toBe('completed');
    expect(state().confidenceScores['SQ-1']).toBe(0.65);
    expect(state().subQuestionStates['SQ-1']).toBe('escalate');
  });

  it('streams claims, then done replaces them with the final list', () => {
    apply({ type: 'claim', claim: { claim: 'A', source_ids: [] } });
    expect(state().claims).toHaveLength(1);
    apply({ type: 'done', final_answer: 'Answer', claims: [{ claim: 'A', source_ids: [] }, { claim: 'B', source_ids: [] }] });
    expect(state().status).toBe('done');
    expect(state().claims.map((c) => c.claim)).toEqual(['A', 'B']);
  });

  it('keeps done/error status even if a late status event arrives', () => {
    apply({ type: 'error', message: 'Agent failed' });
    apply({ type: 'status', status: 'executing' });
    expect(state().status).toBe('error');
    expect(state().error).toBe('Agent failed');
  });
});
