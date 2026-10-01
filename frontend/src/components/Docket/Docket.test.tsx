import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { SubQuestion } from '../../api/types';
import type { CascadeNode } from '../../store/agentState';
import { Docket } from './Docket';

const sqs: SubQuestion[] = [
  { id: 'SQ-1', question: 'Who competes with NVIDIA according to its 10-K filing?', preferred_tool: 'graph', dependencies: [], order: 0, status: 'completed' },
  { id: 'SQ-2', question: 'How does NVIDIA describe its competitive position?', preferred_tool: 'vector', dependencies: [], order: 1, status: 'running' },
];

const nodes: CascadeNode[] = [
  { id: 'n0', subQuestionId: 'SQ-1', tool: 'graph', state: 'escalate', confidence: 0.65, isEscalation: false },
  // Last attempt for SQ-1 failed — it must not decide the sub-question's state
  { id: 'n1', subQuestionId: 'SQ-1', tool: 'vision', state: 'flagged', confidence: 0.1, isEscalation: true },
  { id: 'n2', subQuestionId: 'SQ-2', tool: 'vector', state: 'running', isEscalation: false },
];

function renderDocket(onSelect = vi.fn(), active: string | null = null) {
  render(
    <Docket
      subQuestions={sqs}
      cascadeNodes={nodes}
      confidenceScores={{ 'SQ-1': 0.65 }}
      subQuestionStates={{ 'SQ-1': 'escalate' }}
      activeSubQuestionId={active}
      onSelectSubQuestion={onSelect}
    />,
  );
  return onSelect;
}

describe('Docket', () => {
  it('shows each full sub-question as a tab', () => {
    renderDocket();
    const tabs = screen.getAllByRole('tab');
    expect(tabs).toHaveLength(2);
    expect(tabs[0]).toHaveTextContent('Who competes with NVIDIA according to its 10-K filing?');
  });

  it("uses the backend's final state, not the last attempt's", () => {
    renderDocket();
    const first = screen.getAllByRole('tab')[0];
    expect(first).toHaveTextContent('Escalated'); // escalate state label
    expect(first).toHaveTextContent('0.65');
    expect(first).not.toHaveTextContent('Flagged');
  });

  it('shows no badge while a sub-question is still running', () => {
    renderDocket();
    const second = screen.getAllByRole('tab')[1];
    expect(second.querySelector('.status-badge')).toBeNull();
    expect(second.querySelector('.docket-tab__dot--running')).not.toBeNull();
  });

  it('is a single tab stop and arrow keys move the selection', () => {
    const onSelect = renderDocket();
    const tabs = screen.getAllByRole('tab');
    expect(tabs.map((t) => t.getAttribute('tabindex'))).toEqual(['0', '-1']);
    fireEvent.keyDown(tabs[0], { key: 'ArrowDown' });
    expect(onSelect).toHaveBeenCalledWith('SQ-2');
    fireEvent.keyDown(tabs[0], { key: 'End' });
    expect(onSelect).toHaveBeenLastCalledWith('SQ-2');
  });

  it('points every tab at the trace ledger it controls', () => {
    renderDocket(vi.fn(), 'SQ-1');
    for (const tab of screen.getAllByRole('tab')) {
      expect(tab).toHaveAttribute('aria-controls', 'trace-ledger');
    }
    expect(screen.getAllByRole('tab')[0]).toHaveAttribute('aria-selected', 'true');
  });
});
