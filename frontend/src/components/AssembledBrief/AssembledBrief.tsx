/**
 * AssembledBrief — the answer, rendered as hoverable ClaimSpans.
 *
 * Each claim previews its evidence on hover/focus and pins it on click.
 * Unverified claims are flagged inline, never dropped. A summary row counts
 * verified vs. unverified claims.
 */

import { CheckCircle2, MousePointerClick, TriangleAlert } from 'lucide-react';
import { isClaimVerified, type Claim, type QueryStatus } from '../../api/types';
import { Skeleton } from '../shared/Skeleton';
import { ClaimSpan } from './ClaimSpan';
import './AssembledBrief.css';

interface AssembledBriefProps {
  claims: Claim[];
  status: QueryStatus;
  hoveredClaim: number | null;
  pinnedClaim: number | null;
  onClaimHover: (claimIndex: number | null) => void;
  onClaimClick: (claimIndex: number) => void;
  /** Answer text to show when synthesis produced no structured claims. */
  finalAnswer?: string;
  /** Hovering a claim previews its evidence (docked inspector); otherwise click opens it. */
  hoverPreview?: boolean;
}

const waitingCopy: Partial<Record<QueryStatus, string>> = {
  pending: 'Connecting to the agent…',
  queued: 'Waiting for the agent — another query is running.',
  fetching_schema: 'Reading the knowledge graph schema…',
  decomposing: 'Breaking the question into sub-questions…',
  executing: 'Gathering evidence — the answer is assembled once every sub-question is answered.',
  synthesizing: 'Writing the answer from the gathered evidence…',
  error: 'The run stopped before an answer was assembled.',
};

export function AssembledBrief({
  claims,
  status,
  hoveredClaim,
  pinnedClaim,
  onClaimHover,
  onClaimClick,
  finalAnswer,
  hoverPreview = true,
}: AssembledBriefProps) {
  if (claims.length === 0) {
    const doneWithoutClaims = status === 'done';
    const inProgress = status !== 'done' && status !== 'error';
    return (
      <section className="brief brief--empty" aria-labelledby="brief-title">
        <div className="brief__head">
          <h2 id="brief-title" className="brief__title">Answer</h2>
        </div>
        {doneWithoutClaims && finalAnswer ? (
          <>
            <p className="brief__placeholder">No sourced claims could be produced. The agent reported:</p>
            <p className="brief__fallback">{finalAnswer}</p>
          </>
        ) : (
          <>
            <p className="brief__placeholder">
              {waitingCopy[status] ?? (doneWithoutClaims ? 'No answer was produced.' : 'Assembling the answer…')}
            </p>
            {inProgress && (
              <div className="brief__skeleton" aria-hidden="true">
                <Skeleton height="14px" />
                <Skeleton height="14px" width="92%" />
                <Skeleton height="14px" width="64%" />
              </div>
            )}
          </>
        )}
      </section>
    );
  }

  const verified = claims.filter(isClaimVerified).length;
  const unverified = claims.length - verified;

  return (
    <section className="brief" aria-labelledby="brief-title">
      <div className="brief__head">
        <h2 id="brief-title" className="brief__title">Answer</h2>
        <div className="brief__summary">
          <span className="chip num">{claims.length} claims</span>
          <span className="chip chip--verified num">
            <CheckCircle2 size={12} /> {verified} sourced
          </span>
          {unverified > 0 && (
            <span className="chip chip--flagged num">
              <TriangleAlert size={12} /> {unverified} unverified
            </span>
          )}
        </div>
      </div>
      <p className="brief__hint">
        <MousePointerClick size={13} aria-hidden="true" />
        {hoverPreview
          ? 'Hover a claim to preview its evidence, click to pin it.'
          : 'Click a claim to open its evidence.'}
      </p>
      <div className="brief__content">
        {claims.map((claim, i) => (
          <ClaimSpan
            key={i}
            claim={claim}
            index={i}
            isHovered={hoveredClaim === i}
            isPinned={pinnedClaim === i}
            onHover={onClaimHover}
            onClick={onClaimClick}
          />
        ))}
      </div>
    </section>
  );
}
