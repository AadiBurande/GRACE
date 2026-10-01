/**
 * useSubmitQuery — POST /query, remember it, and open its workspace.
 *
 * Shared by the composer, the example-question list and the command palette.
 */

import { useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ApiError, submitQuery } from '../api/client';
import { useQueryHistory } from './useQueryHistory';

export function useSubmitQuery() {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { addEntry } = useQueryHistory();
  const navigate = useNavigate();

  const submit = useCallback(
    async (question: string) => {
      const q = question.trim();
      if (!q) return;
      setSubmitting(true);
      setError(null);
      try {
        const { query_id } = await submitQuery(q);
        addEntry(query_id, q);
        navigate(`/query/${query_id}`);
      } catch (err) {
        if (err instanceof ApiError && err.status === 422) {
          setError('That question is too short. Ask at least a few words.');
        } else if (err instanceof ApiError && err.status < 500) {
          setError(`The backend rejected the question (${err.status}).`);
        } else {
          setError(
            "Couldn't reach the GRACE backend. Start it with `poetry run uvicorn app.main:app --reload` " +
              'in backend/, then try again.',
          );
        }
      } finally {
        setSubmitting(false);
      }
    },
    [addEntry, navigate],
  );

  return { submit, submitting, error, clearError: () => setError(null) };
}
