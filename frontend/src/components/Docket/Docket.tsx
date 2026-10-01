/**
 * Docket — ARIA tablist of sub-questions.
 *
 * Arrow-key navigable. Shows decomposition phase of the agent.
 * Status dots change color as confidence scores arrive.
 */

import { useState, useRef, useCallback } from 'react';
import type { SubQuestion, ConfidenceState } from '../../api/types';
import type { CascadeNode } from '../../store/agentState';
import { DocketTab } from './DocketTab';
import './Docket.css';

interface DocketProps {
  subQuestions: SubQuestion[];
  cascadeNodes: CascadeNode[];
  confidenceScores: Record<string, number>;
  /** Final state per sub-question from the backend (absent for the fixture). */
  subQuestionStates?: Record<string, ConfidenceState>;
  activeSubQuestionId: string | null;
  onSelectSubQuestion: (id: string) => void;
}

function getSubQuestionState(
  sq: SubQuestion,
  cascadeNodes: CascadeNode[],
  finalState: ConfidenceState | undefined,
): ConfidenceState | 'running' | 'pending' {
  // Once answered, the sub-question's state is its best result — not whatever
  // the last escalation attempt scored.
  if (finalState) return finalState;
  if (sq.status === 'failed') return 'flagged';
  const nodes = cascadeNodes.filter((n) => n.subQuestionId === sq.id);
  if (nodes.length === 0) return 'pending';
  const last = nodes[nodes.length - 1];
  if (last.state === 'running') return 'running';
  if (last.state === 'pending') return 'pending';
  return last.state;
}

export function Docket({
  subQuestions,
  cascadeNodes,
  confidenceScores,
  subQuestionStates = {},
  activeSubQuestionId,
  onSelectSubQuestion,
}: DocketProps) {
  const tabsRef = useRef<HTMLDivElement>(null);
  const [focusedIndex, setFocusedIndex] = useState(0);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      let nextIndex = focusedIndex;
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
        e.preventDefault();
        nextIndex = (focusedIndex + 1) % subQuestions.length;
      } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
        e.preventDefault();
        nextIndex = (focusedIndex - 1 + subQuestions.length) % subQuestions.length;
      } else if (e.key === 'Home') {
        e.preventDefault();
        nextIndex = 0;
      } else if (e.key === 'End') {
        e.preventDefault();
        nextIndex = subQuestions.length - 1;
      } else {
        return;
      }

      setFocusedIndex(nextIndex);
      onSelectSubQuestion(subQuestions[nextIndex].id);

      // Focus the tab button
      const tabs = tabsRef.current?.querySelectorAll('[role="tab"]');
      (tabs?.[nextIndex] as HTMLElement)?.focus();
    },
    [focusedIndex, subQuestions, onSelectSubQuestion],
  );

  if (subQuestions.length === 0) {
    return (
      <div className="docket docket--empty">
        <h2 className="docket__title">Sub-questions</h2>
        <p className="docket__empty-text">Waiting for decomposition…</p>
      </div>
    );
  }

  return (
    <div className="docket">
      <h2 className="docket__title">
        Sub-questions <span className="docket__count num">{subQuestions.length}</span>
      </h2>
      <div
        ref={tabsRef}
        role="tablist"
        aria-label="Sub-questions"
        aria-orientation="vertical"
        className="docket__tabs"
        onKeyDown={handleKeyDown}
      >
        {subQuestions.map((sq, i) => {
          const state = getSubQuestionState(sq, cascadeNodes, subQuestionStates[sq.id]);
          return (
            <DocketTab
              key={sq.id}
              subQuestion={sq}
              isActive={sq.id === activeSubQuestionId}
              isFocusTarget={
                activeSubQuestionId
                  ? sq.id === activeSubQuestionId
                  : i === Math.min(focusedIndex, subQuestions.length - 1)
              }
              confidence={confidenceScores[sq.id]}
              state={state}
              onClick={() => {
                setFocusedIndex(i);
                onSelectSubQuestion(sq.id);
              }}
            />
          );
        })}
      </div>
    </div>
  );
}
