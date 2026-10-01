import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { Claim } from '../../api/types';
import { isClaimVerified } from '../../api/types';
import { AssembledBrief } from './AssembledBrief';

const claims: Claim[] = [
  { claim: 'NVIDIA names AMD and Intel as competitors.', source_ids: ['E1: …'], evidence_ids: ['E1', 'E2'], verified: true },
  { claim: 'NVIDIA is diversifying its foundries.', source_ids: [], evidence_ids: [], verified: false },
];

function renderBrief(overrides: Partial<Parameters<typeof AssembledBrief>[0]> = {}) {
  const onClaimHover = vi.fn();
  const onClaimClick = vi.fn();
  render(
    <AssembledBrief
      claims={claims}
      status="done"
      hoveredClaim={null}
      pinnedClaim={null}
      onClaimHover={onClaimHover}
      onClaimClick={onClaimClick}
      {...overrides}
    />,
  );
  return { onClaimHover, onClaimClick };
}

describe('isClaimVerified', () => {
  it('treats either flag set to false as unverified', () => {
    expect(isClaimVerified({ claim: 'a', source_ids: [] })).toBe(true);
    expect(isClaimVerified({ claim: 'a', source_ids: [], verified: false })).toBe(false);
    expect(isClaimVerified({ claim: 'a', source_ids: [], validated: false })).toBe(false);
  });
});

describe('AssembledBrief', () => {
  it('renders each claim with its evidence IDs as citation chips', () => {
    renderBrief();
    const claim = screen.getByRole('button', { name: /Claim 1: NVIDIA names AMD/ });
    const chips = [...claim.querySelectorAll('.claim-span__chip')].map((c) => c.textContent);
    expect(chips).toEqual(['E1', 'E2']);
  });

  it('summarises sourced vs. unverified claims', () => {
    renderBrief();
    expect(screen.getByText(/1 sourced/)).toBeInTheDocument();
    expect(screen.getByText(/1 unverified/)).toBeInTheDocument();
  });

  it('marks unverified claims visibly, with a gap before the text', () => {
    renderBrief();
    const flagged = screen.getByRole('button', { name: /Claim 2, unverified/ });
    expect(flagged).toHaveClass('claim-span--flagged');
    const label = flagged.querySelector('.claim-span__flag');
    const text = flagged.querySelector('.claim-span__text');
    expect(label).toHaveTextContent('Unverified');
    // Label and claim text are separate elements (spacing comes from the label's margin)
    expect(label?.nextElementSibling).toBe(text);
  });

  it('previews on hover and keyboard focus, pins on click and Enter', () => {
    const { onClaimHover, onClaimClick } = renderBrief();
    const first = screen.getByRole('button', { name: /Claim 1/ });
    fireEvent.mouseEnter(first);
    fireEvent.focus(first);
    expect(onClaimHover).toHaveBeenCalledWith(0);
    fireEvent.mouseLeave(first);
    expect(onClaimHover).toHaveBeenLastCalledWith(null);
    fireEvent.click(first);
    fireEvent.keyDown(first, { key: 'Enter' });
    expect(onClaimClick).toHaveBeenCalledTimes(2);
  });

  it('shows a progress message while the run is still going', () => {
    renderBrief({ claims: [], status: 'executing' });
    expect(screen.getByText(/Gathering evidence/)).toBeInTheDocument();
  });

  it('shows the agent message when a finished run produced no claims', () => {
    renderBrief({ claims: [], status: 'done', finalAnswer: 'Insufficient evidence was retrieved.' });
    expect(screen.getByText('Insufficient evidence was retrieved.')).toBeInTheDocument();
  });
});
