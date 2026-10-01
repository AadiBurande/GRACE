/**
 * useQueryStream — feeds a query's live agent events into the Zustand store.
 *
 * - 'fixture': loads the saved example run (no backend needed).
 * - Any other id: opens an EventSource on GET /query/{id}/stream. If the
 *   stream errors before the run finishes, it closes the stream and polls
 *   GET /query/{id}/events?after=<lastSeq> every 2s instead — same events,
 *   de-duplicated by seq, so nothing is lost or applied twice.
 *
 * Once the run is done, the resolved source records for the Evidence
 * Drawer are fetched with TanStack Query.
 */

import { useEffect } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { AgentStreamEvent, SourceReference } from '../api/types';
import { ApiError, getQueryEvents, getQuerySources, getStreamUrl } from '../api/client';
import { useAgentStore } from '../store/agentState';
import {
  fixtureEvidenceText,
  fixtureProvenanceRecords,
  fixtureQueryState,
} from '../fixtures/queryFixture';

export const FIXTURE_QUERY_ID = 'fixture';

const POLL_INTERVAL_MS = 2000;

interface QueryStreamResult {
  provenanceRecords: SourceReference[];
  evidenceText: Record<string, string>;
  sourcesLoading: boolean;
  sourcesError: string | null;
}

const EMPTY_RECORDS: SourceReference[] = [];
const EMPTY_TEXT: Record<string, string> = {};

export function useQueryStream(queryId: string | undefined): QueryStreamResult {
  const isFixture = queryId === FIXTURE_QUERY_ID;

  useEffect(() => {
    const store = useAgentStore.getState();
    store.reset();
    if (!queryId) return;

    if (isFixture) {
      const { provenanceRecords: _records, ...state } = fixtureQueryState;
      useAgentStore.setState({ ...state, error: null, connection: 'closed' });
      return;
    }

    store.startQuery(queryId);

    let closed = false;
    let source: EventSource | null = null;
    let pollTimer: ReturnType<typeof setTimeout> | undefined;

    const finish = () => {
      closed = true;
      source?.close();
      clearTimeout(pollTimer);
      useAgentStore.getState().setConnection('closed');
    };

    const handle = (event: AgentStreamEvent) => {
      useAgentStore.getState().applyEvent(event);
      if (event.type === 'done' || event.type === 'error') finish();
    };

    const poll = async () => {
      if (closed) return;
      const { lastSeq, setConnection, setError } = useAgentStore.getState();
      try {
        const res = await getQueryEvents(queryId, lastSeq);
        if (closed) return;
        setConnection('polling');
        res.events.forEach(handle);
        if (res.finished && !closed) {
          finish();
          return;
        }
      } catch (err) {
        if (closed) return;
        if (err instanceof ApiError && err.status === 404) {
          setError(
            "This query wasn't found on the backend. The link may be wrong, or the backend restarted " +
              'before the run finished. Ask the question again to start a new run.',
          );
          finish();
          return;
        }
        // Backend unreachable — keep trying, show that we're reconnecting
        setConnection('reconnecting');
      }
      pollTimer = setTimeout(poll, POLL_INTERVAL_MS);
    };

    source = new EventSource(getStreamUrl(queryId));
    source.onopen = () => {
      if (!closed) useAgentStore.getState().setConnection('streaming');
    };
    source.onmessage = (message) => {
      try {
        handle(JSON.parse(message.data) as AgentStreamEvent);
      } catch {
        // Ignore a malformed message; the next poll or event catches up.
      }
    };
    source.onerror = () => {
      if (closed) return;
      // Stream dropped (or never opened) before the run finished — fall back to polling
      source?.close();
      useAgentStore.getState().setConnection('reconnecting');
      void poll();
    };

    return () => {
      closed = true;
      source?.close();
      clearTimeout(pollTimer);
    };
  }, [queryId, isFixture]);

  const status = useAgentStore((s) => s.status);
  const sourcesQuery = useQuery({
    queryKey: ['query-sources', queryId],
    queryFn: () => getQuerySources(queryId!),
    enabled: !!queryId && !isFixture && status === 'done',
    staleTime: Infinity,
    retry: 2,
  });

  if (isFixture) {
    return {
      provenanceRecords: fixtureProvenanceRecords,
      evidenceText: fixtureEvidenceText,
      sourcesLoading: false,
      sourcesError: null,
    };
  }
  return {
    provenanceRecords: sourcesQuery.data?.records ?? EMPTY_RECORDS,
    evidenceText: EMPTY_TEXT,
    sourcesLoading: sourcesQuery.isLoading,
    sourcesError: sourcesQuery.error ? String(sourcesQuery.error.message) : null,
  };
}
