/**
 * TraceLedger — panel hosting the Confidence Cascade.
 *
 * Wraps CascadeLine with a title, an empty state, and a live region
 * that announces new tool calls and escalations as they arrive.
 */

import { useEffect, useRef } from 'react';
import type { CascadeNode } from '../../store/agentState';
import { usePrefersReducedMotion } from '../../hooks/usePrefersReducedMotion';
import { LiveRegion } from '../shared/LiveRegion';
import { toolLabels } from '../shared/ToolIcon';
import { CascadeLine } from './CascadeLine';
import './TraceLedger.css';

interface TraceLedgerProps {
  nodes: CascadeNode[];
  highlightedSubQuestionId: string | null;
  onNodeClick: (nodeId: string, subQuestionId: string) => void;
  /** The run is still going: show a live indicator at the end of the line. */
  running?: boolean;
}

function announcement(nodes: CascadeNode[]): string {
  const last = nodes[nodes.length - 1];
  if (!last) return '';
  if (last.isEscalation && last.fromTool) {
    return `Escalated from ${toolLabels[last.fromTool]} to ${toolLabels[last.tool]}. ${last.escalationReason ?? ''}`;
  }
  return `${nodes.length} tool call${nodes.length === 1 ? '' : 's'} so far. Latest: ${toolLabels[last.tool]}, ${last.state}.`;
}

export function TraceLedger({ nodes, highlightedSubQuestionId, onNodeClick, running = false }: TraceLedgerProps) {
  const reducedMotion = usePrefersReducedMotion();
  const sectionRef = useRef<HTMLElement>(null);
  const escalationCount = nodes.filter((n) => n.isEscalation).length;

  // Bring the highlighted sub-question's nodes into view (e.g. from a claim hover)
  useEffect(() => {
    if (!highlightedSubQuestionId) return;
    const first = sectionRef.current?.querySelector('.cascade-node--highlighted');
    first?.scrollIntoView({ block: 'nearest', behavior: reducedMotion ? 'auto' : 'smooth' });
  }, [highlightedSubQuestionId, reducedMotion]);

  return (
    <section
      ref={sectionRef}
      id="trace-ledger"
      className="trace-ledger"
      aria-labelledby="trace-ledger-title"
    >
      <div className="trace-ledger__head">
        <h2 id="trace-ledger-title" className="trace-ledger__title">Trace ledger</h2>
        <span className="trace-ledger__meta num">
          {nodes.length} tool call{nodes.length === 1 ? '' : 's'}
          {escalationCount > 0 && ` · ${escalationCount} escalation${escalationCount === 1 ? '' : 's'}`}
        </span>
      </div>
      {nodes.length === 0 ? (
        <p className="trace-ledger__empty">No tool calls yet. They appear here as the agent runs them.</p>
      ) : (
        <CascadeLine
          nodes={nodes}
          highlightedSubQuestionId={highlightedSubQuestionId}
          onNodeClick={onNodeClick}
          reducedMotion={reducedMotion}
        />
      )}
      {running && nodes.length > 0 && (
        <p className="trace-ledger__live" aria-hidden="true">
          <span className="trace-ledger__live-dot" /> Listening for the next step…
        </p>
      )}
      <LiveRegion message={announcement(nodes)} />
    </section>
  );
}
