/**
 * DocketTab — a single sub-question tab in the docket tablist.
 *
 * Shows: confidence ring (state + score), ID, routed tool, question text,
 * and the final status badge once answered.
 */

import type { SubQuestion, ConfidenceState } from '../../api/types';
import { ToolIcon, toolLabels } from '../shared/ToolIcon';
import { StatusBadge } from '../shared/StatusBadge';
import { ConfidenceRing } from '../ui/primitives';
import './Docket.css';

interface DocketTabProps {
  subQuestion: SubQuestion;
  isActive: boolean;
  /** Receives keyboard focus in the roving-tabindex tablist. */
  isFocusTarget: boolean;
  confidence?: number;
  state?: ConfidenceState | 'running' | 'pending';
  onClick: () => void;
}

export function DocketTab({
  subQuestion,
  isActive,
  isFocusTarget,
  confidence,
  state = 'pending',
  onClick,
}: DocketTabProps) {
  const answered = state !== 'pending' && state !== 'running';
  return (
    <button
      role="tab"
      aria-selected={isActive}
      aria-controls="trace-ledger"
      id={`tab-${subQuestion.id}`}
      className={`docket-tab docket-tab--${state} ${isActive ? 'docket-tab--active' : ''}`}
      onClick={onClick}
      tabIndex={isFocusTarget ? 0 : -1}
    >
      <span className={`docket-tab__dot docket-tab__dot--${state}`}>
        <ConfidenceRing state={state} value={answered ? confidence : undefined} size={30} showLabel />
      </span>
      <span className="docket-tab__content">
        <span className="docket-tab__header">
          <span className="docket-tab__id">{subQuestion.id}</span>
          <span className="docket-tab__tool">
            <ToolIcon tool={subQuestion.preferred_tool} size={12} />
            {toolLabels[subQuestion.preferred_tool]}
          </span>
        </span>
        <span className="docket-tab__question">{subQuestion.question}</span>
        {answered && (
          <span className="docket-tab__badge">
            <StatusBadge state={state} score={confidence} size="sm" />
          </span>
        )}
        {state === 'running' && <span className="docket-tab__running">Working…</span>}
      </span>
    </button>
  );
}
