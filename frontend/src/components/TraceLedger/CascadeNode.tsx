/**
 * CascadeNode — one tool call on the trace line.
 *
 * Shows the tool, its sub-question, latency, source count and confidence,
 * plus the scorer's one-line justification. Escalation nodes branch off the
 * line and carry the fork (from → to, with the score that triggered it) and
 * the reason.
 */

import type { ConfidenceState } from '../../api/types';
import type { CascadeNode as CascadeNodeType } from '../../store/agentState';
import { ToolIcon, toolLabels } from '../shared/ToolIcon';
import { StatusBadge } from '../shared/StatusBadge';
import { ArrowRight, Clock, Files } from 'lucide-react';
import './TraceLedger.css';

interface CascadeNodeProps {
  node: CascadeNodeType;
  isHighlighted: boolean;
  onClick: () => void;
}

const stateWords: Record<CascadeNodeType['state'], string> = {
  verified: 'verified',
  escalate: 'mid confidence',
  flagged: 'low confidence',
  running: 'running',
  pending: 'pending',
};

export function CascadeNodeComponent({ node, isHighlighted, onClick }: CascadeNodeProps) {
  const label =
    `${node.isEscalation ? `Escalated from ${toolLabels[node.fromTool ?? node.tool]} to ` : ''}` +
    `${toolLabels[node.tool]}, ${stateWords[node.state]}` +
    `${node.confidence !== undefined ? `, confidence ${node.confidence.toFixed(2)}` : ''}`;

  return (
    <button
      className={`cascade-node cascade-node--${node.state} ${isHighlighted ? 'cascade-node--highlighted' : ''} ${node.isEscalation ? 'cascade-node--escalation' : ''}`}
      onClick={onClick}
      aria-label={label}
      aria-pressed={isHighlighted}
      data-node-id={node.id}
      data-sub-question-id={node.subQuestionId}
    >
      <span className="cascade-node__rail" aria-hidden="true">
        <span className={`cascade-node__dot cascade-node__dot--${node.state}`} />
      </span>

      <span className="cascade-node__card">
        {node.isEscalation && node.fromTool && (
          <span className="cascade-node__fork">
            <ToolIcon tool={node.fromTool} size={12} />
            <span className="cascade-node__fork-score num">{node.oldConfidence?.toFixed(2)}</span>
            <ArrowRight size={12} />
            <ToolIcon tool={node.tool} size={12} />
            <span className="cascade-node__fork-label">Escalated</span>
          </span>
        )}

        <span className="cascade-node__main">
          <span className={`cascade-node__tool-icon cascade-node__tool-icon--${node.tool}`}>
            <ToolIcon tool={node.tool} size={14} />
          </span>
          <span className="cascade-node__title">
            <span className="cascade-node__tool-name">{toolLabels[node.tool]}</span>
            <span className="cascade-node__sq">{node.subQuestionId}</span>
            {node.isSupplementary && <span className="cascade-node__tag">supplementary</span>}
          </span>
          <StatusBadge state={node.state as ConfidenceState} score={node.confidence} size="sm" />
        </span>

        {(node.latencyMs !== undefined || node.sourceCount !== undefined) && (
          <span className="cascade-node__stats">
            {node.latencyMs !== undefined && (
              <span className="cascade-node__latency num">
                <Clock size={11} /> {Math.round(node.latencyMs)}ms
              </span>
            )}
            {node.sourceCount !== undefined && (
              <span className="cascade-node__latency num">
                <Files size={11} /> {node.sourceCount} source{node.sourceCount === 1 ? '' : 's'}
              </span>
            )}
          </span>
        )}

        {node.isEscalation && node.escalationReason && (
          <span className="cascade-node__escalation-reason">
            <span className="cascade-node__reason-label">Why: </span>
            {node.escalationReason}
          </span>
        )}

        {node.justification && (
          <span className="cascade-node__justification">{node.justification}</span>
        )}
      </span>
    </button>
  );
}
