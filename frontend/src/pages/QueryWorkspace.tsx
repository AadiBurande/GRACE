/**
 * QueryWorkspace — the case file for one query (/query/:id).
 *
 * Layout: sticky header (question, phase steps, actions, follow-up bar) →
 * sub-question rail | answer + trace | evidence inspector. State comes from
 * the Zustand agent store, fed live by useQueryStream (SSE with polling
 * fallback) or the saved fixture run.
 */

import { useCallback, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, Check, FileSearch, Info, Link2, RefreshCw, ScrollText } from 'lucide-react';
import { getQueryTrace } from '../api/client';
import type { QueryStatus } from '../api/types';
import { useAgentStore } from '../store/agentState';
import { useMediaQuery } from '../hooks/useMediaQuery';
import { FIXTURE_QUERY_ID, useQueryStream } from '../hooks/useQueryStream';
import { QueryIntake } from '../components/QueryIntake/QueryIntake';
import { Docket } from '../components/Docket/Docket';
import { TraceLedger } from '../components/TraceLedger/TraceLedger';
import { RawTraceModal } from '../components/TraceLedger/RawTraceModal';
import { EvidenceDrawer } from '../components/EvidenceDrawer/EvidenceDrawer';
import { AssembledBrief } from '../components/AssembledBrief/AssembledBrief';
import { Skeleton } from '../components/shared/Skeleton';
import { EmptyState, StepProgress } from '../components/ui/primitives';
import './QueryWorkspace.css';

const statusLabels: Record<QueryStatus, string> = {
  pending: 'Connecting',
  queued: 'Queued',
  fetching_schema: 'Reading schema',
  decomposing: 'Decomposing',
  executing: 'Running tools',
  synthesizing: 'Assembling brief',
  done: 'Done',
  error: 'Stopped',
};

const phaseSteps = [
  { key: 'schema', label: 'Schema' },
  { key: 'decompose', label: 'Decompose' },
  { key: 'retrieve', label: 'Retrieve' },
  { key: 'brief', label: 'Brief' },
];

const phaseIndex: Partial<Record<QueryStatus, number>> = {
  pending: -1,
  queued: -1,
  fetching_schema: 0,
  decomposing: 1,
  executing: 2,
  synthesizing: 3,
};

export function QueryWorkspace() {
  const { id } = useParams<{ id: string }>();
  const { provenanceRecords, evidenceText, sourcesLoading, sourcesError } = useQueryStream(id);

  const queryId = useAgentStore((s) => s.queryId);
  const userQuestion = useAgentStore((s) => s.userQuestion);
  const resolvedCompany = useAgentStore((s) => s.resolvedCompany);
  const status = useAgentStore((s) => s.status);
  const error = useAgentStore((s) => s.error);
  const connection = useAgentStore((s) => s.connection);
  const subQuestions = useAgentStore((s) => s.subQuestions);
  const cascadeNodes = useAgentStore((s) => s.cascadeNodes);
  const confidenceScores = useAgentStore((s) => s.confidenceScores);
  const subQuestionStates = useAgentStore((s) => s.subQuestionStates);
  const toolHistory = useAgentStore((s) => s.toolHistory);
  const escalations = useAgentStore((s) => s.escalations);
  const claims = useAgentStore((s) => s.claims);
  const finalAnswer = useAgentStore((s) => s.finalAnswer);

  const [activeSubQuestionId, setActiveSubQuestionId] = useState<string | null>(null);
  const [hoveredClaim, setHoveredClaim] = useState<number | null>(null);
  const [pinnedClaim, setPinnedClaim] = useState<number | null>(null);
  const [rawTraceOpen, setRawTraceOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  const isFixture = id === FIXTURE_QUERY_ID;
  // Below 1600px the evidence opens as an overlay sheet. There, hover previews
  // would cover the answer (and flicker as the pointer leaves the claim), so
  // only a click opens it; hovering still highlights the claim's trace nodes.
  const evidenceIsOverlay = useMediaQuery('(max-width: 1599px)');
  const focusedClaim = pinnedClaim ?? hoveredClaim;
  const openClaim = evidenceIsOverlay ? pinnedClaim : focusedClaim;

  // Set while focus is handed back to a claim, so that refocus doesn't reopen a preview
  const suppressFocusPreview = useRef(false);
  const handleClaimHover = useCallback((index: number | null) => {
    if (index !== null && suppressFocusPreview.current) {
      suppressFocusPreview.current = false;
      return;
    }
    setHoveredClaim(index);
  }, []);

  const closeDrawer = useCallback(() => {
    // Return focus to the claim that opened a pinned drawer
    if (pinnedClaim !== null) {
      const claimEl = document.querySelectorAll<HTMLElement>('.claim-span')[pinnedClaim];
      suppressFocusPreview.current = true;
      setTimeout(() => claimEl?.focus({ preventScroll: true }), 0);
    }
    setPinnedClaim(null);
    setHoveredClaim(null);
  }, [pinnedClaim]);
  const closeRawTrace = useCallback(() => setRawTraceOpen(false), []);
  const togglePin = useCallback(
    (index: number) => setPinnedClaim((current) => (current === index ? null : index)),
    [],
  );

  // A claim's sub-question, via the source records it cites — used to
  // highlight the trace nodes that produced it while the claim is open.
  const claimSubQuestionId = useMemo(() => {
    if (focusedClaim === null) return null;
    const claim = claims[focusedClaim];
    if (!claim) return null;
    if (claim.sub_question_id) return claim.sub_question_id;
    const ids = [...(claim.evidence_ids ?? []), ...claim.source_ids];
    const record = provenanceRecords.find((r) => ids.includes(r.source_id) && r.sub_question_id);
    return record?.sub_question_id ?? null;
  }, [focusedClaim, claims, provenanceRecords]);
  const highlightedSubQuestionId = claimSubQuestionId ?? activeSubQuestionId;

  // Raw trace: fixture shows its local log; live queries fetch GET /query/{id}/trace
  const traceQuery = useQuery({
    queryKey: ['query-trace', id],
    queryFn: () => getQueryTrace(id!),
    enabled: rawTraceOpen && !isFixture && status === 'done',
    staleTime: Infinity,
  });
  const rawTracePayload = isFixture
    ? { query_id: queryId, tool_history: toolHistory, escalation_events: escalations }
    : traceQuery.data;

  const copyLink = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      /* clipboard blocked — nothing to do */
    }
  }, []);

  const isWaitingForFirstEvent = !error && subQuestions.length === 0 && status !== 'done';
  const showGrid = !(error && subQuestions.length === 0);
  const errorStep = error ? (subQuestions.length === 0 ? 1 : claims.length === 0 ? 2 : 3) : null;
  const running = status !== 'done' && status !== 'error';

  return (
    <div className="ws">
      <header className="ws__header">
        <div className="ws__header-inner">
          <div className="ws__title-row">
            <div className="ws__title-block">
              <span className={`ws__status ws__status--${status}`} role="status">
                <span className="ws__status-dot" aria-hidden="true" />
                {statusLabels[status] ?? status}
              </span>
              {userQuestion ? (
                <h1 className="ws__question">{userQuestion}</h1>
              ) : (
                <Skeleton height="28px" width="min(560px, 80%)" />
              )}
              {resolvedCompany && (
                <p className="ws__resolution">
                  {resolvedCompany.ticker
                    ? `Interpreted "the company" as ${resolvedCompany.name}${resolvedCompany.reason ? ` — ${resolvedCompany.reason}` : ''}`
                    : `No company named — could be ${resolvedCompany.candidates.join(', ') || 'several companies'}`}
                </p>
              )}
            </div>
            <div className="ws__actions">
              <button type="button" className="btn btn--ghost btn--sm" onClick={copyLink}>
                {copied ? <Check size={14} /> : <Link2 size={14} />}
                {copied ? 'Copied' : 'Copy link'}
              </button>
              {status === 'done' && (
                <button type="button" className="btn btn--secondary btn--sm" onClick={() => setRawTraceOpen(true)}>
                  <ScrollText size={14} />
                  View raw trace
                </button>
              )}
            </div>
          </div>
          <div className="ws__sub-row">
            <StepProgress
              steps={phaseSteps}
              activeIndex={phaseIndex[status] ?? -1}
              complete={status === 'done'}
              errorAt={errorStep}
              label="Run progress"
            />
            <div className="ws__follow-up">
              <QueryIntake compact />
            </div>
          </div>
        </div>
      </header>

      <div className="ws__notices">
        {isFixture && (
          <p className="alert alert--info">
            <Info size={16} />
            <span>Showing a saved example run (fixture data), not a live answer.</span>
          </p>
        )}

        {(connection === 'reconnecting' || connection === 'polling') && (
          <p className="alert alert--warning" role="status">
            <RefreshCw size={16} />
            <span>
              {connection === 'reconnecting'
                ? "Live stream dropped — can't reach the backend, reconnecting…"
                : 'Live stream dropped — checking for updates every 2 seconds.'}
            </span>
          </p>
        )}

        {status === 'queued' && (
          <p className="alert alert--info" role="status">
            <Info size={16} />
            <span>Another query is running. This one starts as soon as it finishes (the local model runs one query at a time).</span>
          </p>
        )}

        {error && (
          <div className="alert alert--error" role="alert">
            <AlertTriangle size={18} />
            <div>
              <p className="alert__title">{error}</p>
              <p>
                <Link to="/">Ask a new question</Link>
                {' · '}
                <Link to={`/query/${FIXTURE_QUERY_ID}`}>See the example run</Link>
              </p>
            </div>
          </div>
        )}
      </div>

      {showGrid && (
        <div className="ws__grid">
          <aside className="ws__rail" aria-label="Sub-questions">
            {isWaitingForFirstEvent ? (
              <div className="ws__skeletons" aria-label="Waiting for the agent">
                <p className="ws__waiting">{status === 'queued' ? 'Queued…' : 'Connecting to the agent…'}</p>
                <Skeleton height="64px" />
                <Skeleton height="64px" />
                <Skeleton height="64px" />
              </div>
            ) : (
              <Docket
                subQuestions={subQuestions}
                cascadeNodes={cascadeNodes}
                confidenceScores={confidenceScores}
                subQuestionStates={subQuestionStates}
                activeSubQuestionId={activeSubQuestionId}
                onSelectSubQuestion={(sqId) =>
                  setActiveSubQuestionId((current) => (current === sqId ? null : sqId))
                }
              />
            )}
          </aside>

          <div className="ws__main">
            <AssembledBrief
              claims={claims}
              status={status}
              hoveredClaim={hoveredClaim}
              pinnedClaim={pinnedClaim}
              onClaimHover={handleClaimHover}
              onClaimClick={togglePin}
              finalAnswer={finalAnswer}
              hoverPreview={!evidenceIsOverlay}
            />
            <TraceLedger
              nodes={cascadeNodes}
              highlightedSubQuestionId={highlightedSubQuestionId}
              onNodeClick={(_nodeId, subQuestionId) => setActiveSubQuestionId(subQuestionId)}
              running={running}
            />
          </div>

          <div className={`ws__evidence ${openClaim !== null ? 'ws__evidence--open' : ''}`}>
            {evidenceIsOverlay && openClaim !== null && (
              <div className="ws__scrim" onClick={closeDrawer} aria-hidden="true" />
            )}
            {openClaim !== null && claims[openClaim] ? (
              <EvidenceDrawer
                isOpen
                onClose={closeDrawer}
                claim={claims[openClaim]}
                claimIndex={openClaim}
                records={provenanceRecords}
                evidenceText={evidenceText}
                autoFocus={pinnedClaim !== null}
                pinned={pinnedClaim !== null}
                loading={sourcesLoading}
                loadError={sourcesError}
              />
            ) : (
              <div className="ws__evidence-empty card">
                <EmptyState icon={<FileSearch size={18} />} title="Evidence inspector">
                  <p>
                    {claims.length > 0
                      ? 'Hover a claim in the answer to preview its source. Click it to pin the evidence here.'
                      : 'Sources appear here once the answer is assembled.'}
                  </p>
                </EmptyState>
              </div>
            )}
          </div>
        </div>
      )}

      <RawTraceModal
        isOpen={rawTraceOpen}
        onClose={closeRawTrace}
        queryId={queryId ?? id ?? null}
        payload={rawTracePayload}
        loading={!isFixture && traceQuery.isLoading}
        error={traceQuery.error ? traceQuery.error.message : null}
      />
    </div>
  );
}
