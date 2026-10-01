/**
 * StatusBadge — verified / escalate / flagged indicator.
 *
 * Never color alone — always includes an icon and text label.
 * Uses the same semantic vocabulary everywhere in the app.
 */

import { CheckCircle2, AlertTriangle, XCircle, Loader2 } from 'lucide-react';
import type { ConfidenceState } from '../../api/types';
import './StatusBadge.css';

interface StatusBadgeProps {
  state: ConfidenceState | 'running' | 'pending';
  label?: string;
  score?: number;
  size?: 'sm' | 'md';
}

const icons = {
  verified: CheckCircle2,
  escalate: AlertTriangle,
  flagged: XCircle,
  running: Loader2,
  pending: Loader2,
};

const labels: Record<string, string> = {
  verified: 'Verified',
  escalate: 'Escalated',
  flagged: 'Flagged',
  running: 'Running',
  pending: 'Pending',
};

export function StatusBadge({ state, label, score, size = 'md' }: StatusBadgeProps) {
  const Icon = icons[state];
  const displayLabel = label ?? labels[state];

  return (
    <span className={`status-badge status-badge--${state} status-badge--${size}`}>
      <Icon
        size={size === 'sm' ? 12 : 14}
        className={state === 'running' || state === 'pending' ? 'status-badge__spinner' : ''}
      />
      <span className="status-badge__label">{displayLabel}</span>
      {score !== undefined && (
        <span className="status-badge__score">{score.toFixed(2)}</span>
      )}
    </span>
  );
}
