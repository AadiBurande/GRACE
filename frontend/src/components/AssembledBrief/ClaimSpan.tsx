/**
 * ClaimSpan — a hoverable sentence in the Assembled Brief.
 *
 * Dotted underline signals "this is sourced." Hover or keyboard focus
 * previews the claim's evidence; click or Enter pins it. A claim whose
 * citations didn't resolve renders in crimson as unverified — never
 * silently dropped, never shown as confident.
 */

import { isClaimVerified, type Claim } from '../../api/types';
import { TriangleAlert } from 'lucide-react';
import './AssembledBrief.css';

interface ClaimSpanProps {
  claim: Claim;
  index: number;
  isHovered: boolean;
  isPinned: boolean;
  onHover: (index: number | null) => void;
  onClick: (index: number) => void;
}

export function ClaimSpan({ claim, index, isHovered, isPinned, onHover, onClick }: ClaimSpanProps) {
  const isVerified = isClaimVerified(claim);
  const citations = claim.evidence_ids?.length ? claim.evidence_ids : [];

  return (
    <span
      className={`claim-span ${isHovered ? 'claim-span--hovered' : ''} ${isPinned ? 'claim-span--pinned' : ''} ${!isVerified ? 'claim-span--flagged' : ''}`}
      style={{ animationDelay: `${index * 70}ms` }}
      onMouseEnter={() => onHover(index)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(index)}
      onBlur={() => onHover(null)}
      onClick={() => onClick(index)}
      role="button"
      tabIndex={0}
      aria-pressed={isPinned}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick(index); } }}
      aria-label={`Claim ${index + 1}${!isVerified ? ', unverified' : ''}: ${claim.claim}. Press Enter to pin its evidence.`}
    >
      {!isVerified && (
        <span className="claim-span__flag" title="Couldn't verify this claim against a source — showing it as unverified.">
          <TriangleAlert size={12} />
          <span className="claim-span__flag-label">Unverified</span>
        </span>
      )}
      <span className="claim-span__text">{claim.claim}</span>
      {citations.length > 0 && (
        <span className="claim-span__cite" aria-hidden="true">
          {citations.map((id) => (
            <span key={id} className="claim-span__chip">{id}</span>
          ))}
        </span>
      )}
    </span>
  );
}
