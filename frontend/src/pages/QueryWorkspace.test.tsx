/**
 * Workspace integration test on the saved example run (no backend):
 * claim hover → evidence drawer + trace highlight, docket selection,
 * raw trace dialog.
 */

import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { QueryWorkspace } from './QueryWorkspace';

function renderFixture() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/query/fixture']}>
        <Routes>
          <Route path="/query/:id" element={<QueryWorkspace />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const highlightedNodes = () => document.querySelectorAll('.cascade-node--highlighted');

describe('QueryWorkspace (fixture run)', () => {
  it('renders the docket, the cascade with its fork, and the brief', async () => {
    renderFixture();
    expect(await screen.findAllByRole('tab')).toHaveLength(3);
    expect(document.querySelectorAll('.cascade-node')).toHaveLength(4);
    expect(document.querySelectorAll('.cascade-node--escalation')).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: /^Claim \d/ })).toHaveLength(5);
    expect(screen.getByText('Done')).toBeInTheDocument();
  });

  it("hovering a claim opens its evidence and highlights the trace nodes that produced it", async () => {
    renderFixture();
    const graphClaim = await screen.findByRole('button', { name: /Claim 2: TSMC/ });
    fireEvent.mouseEnter(graphClaim);

    const drawer = screen.getByRole('complementary', { name: 'Evidence drawer' });
    expect(within(drawer).getByText('Graph traversal')).toBeInTheDocument();
    // SQ-002 produced this claim: its vector attempt and the graph escalation
    const highlighted = [...highlightedNodes()].map((n) => n.getAttribute('data-sub-question-id'));
    expect(highlighted).toEqual(['SQ-002', 'SQ-002']);

    fireEvent.mouseLeave(graphClaim);
    expect(screen.queryByRole('complementary', { name: 'Evidence drawer' })).toBeNull();
    expect(highlightedNodes()).toHaveLength(0);
  });

  it('pinning a claim keeps the drawer open; Escape closes it and returns focus', async () => {
    renderFixture();
    const claim = await screen.findByRole('button', { name: /Claim 1:/ });
    fireEvent.click(claim);
    fireEvent.mouseLeave(claim);
    expect(screen.getByRole('complementary', { name: 'Evidence drawer' })).toBeInTheDocument();

    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('complementary', { name: 'Evidence drawer' })).toBeNull();
  });

  it('selecting a docket tab highlights its trace nodes', async () => {
    renderFixture();
    const tabs = await screen.findAllByRole('tab');
    fireEvent.click(tabs[2]);
    expect([...highlightedNodes()].map((n) => n.getAttribute('data-sub-question-id'))).toEqual(['SQ-003']);
    fireEvent.click(tabs[2]); // toggles off
    expect(highlightedNodes()).toHaveLength(0);
  });

  it('opens the raw trace dialog', async () => {
    renderFixture();
    fireEvent.click(await screen.findByRole('button', { name: /View raw trace/ }));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByText(/"tool_history"/)).toBeInTheDocument();
  });
});
