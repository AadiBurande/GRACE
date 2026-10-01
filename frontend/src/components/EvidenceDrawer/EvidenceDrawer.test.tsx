import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import type { Claim, SourceReference } from '../../api/types';
import { EvidenceDrawer } from './EvidenceDrawer';

const records: SourceReference[] = [
  {
    source_id: 'E1', source_type: 'text_chunk', document_id: 'DOC-NVDA-10-K-2025', page: 11, page_end: 24,
    section: 'Item 1 Business', filing_type: '10-K', chunk_id: 'CH-1', text: 'Our competitors include AMD and Intel.',
  },
  {
    source_id: 'E2', source_type: 'graph_relationship', document_id: 'Knowledge Graph', page: 0,
    node_ids: ['NVIDIA Corporation', 'AMD'], relationship: 'COMPETITOR_OF',
    rows: [{ company: 'NVIDIA Corporation', competitor: 'AMD' }, { company: 'NVIDIA Corporation', competitor: 'Intel' }],
    cypher: 'MATCH (c)-[:COMPETITOR_OF]->(x) RETURN c.name AS company, x.name AS competitor',
  },
  { source_id: 'E3', source_type: 'chart', document_id: 'DOC-NVDA-10-K-2025', page: 44, asset_id: 'IMG-1', image_url: null },
];

function renderDrawer(claim: Claim, extra: Partial<Parameters<typeof EvidenceDrawer>[0]> = {}) {
  const onClose = vi.fn();
  render(
    <EvidenceDrawer isOpen onClose={onClose} claim={claim} claimIndex={0} records={records} evidenceText={{}} {...extra} />,
  );
  return onClose;
}

describe('EvidenceDrawer', () => {
  it("resolves a live claim's evidence_ids to chunk, graph and chart views", () => {
    renderDrawer({ claim: 'x', source_ids: ['E1: human readable'], evidence_ids: ['E1', 'E2', 'E3'], verified: true });
    expect(screen.getByText('Our competitors include AMD and Intel.')).toBeInTheDocument();
    expect(screen.getByText('pp.11–24')).toBeInTheDocument();
    expect(screen.getByText('Item 1 Business')).toBeInTheDocument();
    expect(screen.getByRole('list', { name: 'Graph query results' }).children).toHaveLength(2);
    expect(screen.getByText(/MATCH \(c\)-\[:COMPETITOR_OF\]/)).toBeInTheDocument();
    expect(screen.getByText('Chart asset: IMG-1')).toBeInTheDocument();
  });

  it('resolves fixture-style claims by source_ids', () => {
    renderDrawer({ claim: 'x', source_ids: ['E1'], validated: true });
    expect(screen.getByText('Our competitors include AMD and Intel.')).toBeInTheDocument();
  });

  it('shows the unverified copy for a claim that failed validation', () => {
    renderDrawer({ claim: 'x', source_ids: [], evidence_ids: [], verified: false });
    expect(
      screen.getByText("Couldn't verify this claim against a source — showing it as unverified."),
    ).toBeInTheDocument();
  });

  it("explains why the validator couldn't confirm a claim, and still shows its cited source", () => {
    renderDrawer({
      claim: 'x',
      source_ids: [],
      evidence_ids: ['E1'],
      verified: false,
      validation_notes: ['The figure “$4,737 million” does not appear in the cited evidence.'],
    });
    expect(screen.getByText("The cited source doesn't fully support this claim.")).toBeInTheDocument();
    expect(screen.getByText(/\$4,737 million/)).toBeInTheDocument();
    expect(screen.getByText('Our competitors include AMD and Intel.')).toBeInTheDocument();
  });

  it('says so when a verified claim cites nothing that resolves', () => {
    renderDrawer({ claim: 'x', source_ids: [], evidence_ids: ['E99'], verified: true });
    expect(screen.getByText("No source record matches this claim's citations.")).toBeInTheDocument();
  });

  it('shows loading and load-error states for live sources', () => {
    renderDrawer({ claim: 'x', source_ids: [], evidence_ids: ['E9'], verified: true }, { records: [], loading: true });
    expect(screen.getByText('Loading sources…')).toBeInTheDocument();
  });

  it('closes on Escape and on the close button', () => {
    const onClose = renderDrawer({ claim: 'x', source_ids: ['E1'] });
    fireEvent.keyDown(window, { key: 'Escape' });
    fireEvent.click(screen.getByRole('button', { name: 'Close evidence drawer' }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it('moves focus into the drawer only when pinned', () => {
    const { rerender } = render(
      <EvidenceDrawer isOpen onClose={() => {}} claim={{ claim: 'x', source_ids: ['E1'] }} claimIndex={0} records={records} evidenceText={{}} />,
    );
    expect(document.activeElement).toBe(document.body);
    rerender(
      <EvidenceDrawer isOpen autoFocus onClose={() => {}} claim={{ claim: 'x', source_ids: ['E1'] }} claimIndex={0} records={records} evidenceText={{}} />,
    );
    expect(document.activeElement).toHaveAccessibleName('Close evidence drawer');
  });
});
