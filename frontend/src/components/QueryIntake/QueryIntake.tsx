/**
 * QueryIntake — the question composer.
 *
 * Full variant (landing hero): auto-growing textarea card, Ctrl/⌘+Enter
 * submits, `/` focuses it from anywhere. Compact variant (workspace
 * header): one row, plain Enter submits. Submitting POSTs /query and opens
 * /query/:id right away — the workspace picks up the live stream.
 */

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowUp, Loader2 } from 'lucide-react';
import { useSubmitQuery } from '../../hooks/useSubmitQuery';
import { ToolIcon } from '../shared/ToolIcon';
import { Kbd } from '../ui/primitives';
import { modKeyLabel } from '../../lib/platform';
import './QueryIntake.css';

interface QueryIntakeProps {
  onSubmit?: (question: string) => void;
  isLoading?: boolean;
  /** Slim single-row variant for the query workspace. */
  compact?: boolean;
  /** Pre-fill the input. Read on mount only — pass a `key` to reset it. */
  initialQuestion?: string;
}

export function QueryIntake({
  onSubmit,
  isLoading = false,
  compact = false,
  initialQuestion = '',
}: QueryIntakeProps) {
  const [question, setQuestion] = useState(initialQuestion);
  const { submit, submitting, error } = useSubmitQuery();
  const busy = isLoading || submitting;
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // `/` focuses the composer from anywhere on the landing page
  useEffect(() => {
    if (compact) return;
    function handleSlash(e: KeyboardEvent) {
      const tag = document.activeElement?.tagName;
      if (e.key === '/' && tag !== 'TEXTAREA' && tag !== 'INPUT') {
        e.preventDefault();
        inputRef.current?.focus();
      }
    }
    window.addEventListener('keydown', handleSlash);
    return () => window.removeEventListener('keydown', handleSlash);
  }, [compact]);

  // Grow the textarea with its content (full variant)
  useLayoutEffect(() => {
    const el = inputRef.current;
    if (!el || compact) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [question, compact]);

  const handleSubmit = useCallback(() => {
    const trimmed = question.trim();
    if (!trimmed || busy) return;
    if (onSubmit) onSubmit(trimmed);
    else void submit(trimmed);
  }, [question, busy, onSubmit, submit]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    const plainEnterSubmits = compact && !e.shiftKey;
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey || plainEnterSubmits)) {
      e.preventDefault();
      handleSubmit();
    }
  };

  return (
    <div className={`composer ${compact ? 'composer--compact' : ''}`}>
      <div className="composer__box">
        <textarea
          ref={inputRef}
          id={compact ? 'query-input-compact' : 'query-input'}
          className="composer__input"
          placeholder={compact ? 'Ask a follow-up question…' : 'Ask about risk factors, competitors, board members, revenue…'}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={handleKeyDown}
          rows={compact ? 1 : 2}
          disabled={busy}
          name="question"
          autoComplete="off"
          aria-label="Ask a question about the filings"
          aria-describedby={error ? 'composer-error' : undefined}
        />

        {compact ? (
          <button
            className="composer__submit composer__submit--icon"
            onClick={handleSubmit}
            disabled={!question.trim() || busy}
            aria-label="Submit query"
          >
            {busy ? <Loader2 size={16} className="composer__spinner" /> : <ArrowUp size={16} strokeWidth={2.25} />}
          </button>
        ) : (
          <div className="composer__footer">
            <div className="composer__tools" aria-label="Tools the agent can use">
              <span className="composer__tool"><ToolIcon tool="vector" size={13} /> Vector</span>
              <span className="composer__tool"><ToolIcon tool="graph" size={13} /> Graph</span>
              <span className="composer__tool"><ToolIcon tool="vision" size={13} /> Vision</span>
            </div>
            <span className="composer__hint" aria-hidden="true">
              <Kbd>{modKeyLabel}</Kbd><Kbd>↵</Kbd>
            </span>
            <button
              className="btn btn--primary composer__submit"
              onClick={handleSubmit}
              disabled={!question.trim() || busy}
              aria-label="Submit query"
            >
              {busy ? <Loader2 size={16} className="composer__spinner" /> : null}
              {busy ? 'Starting…' : 'Ask GRACE'}
              {!busy && <ArrowUp size={16} strokeWidth={2.25} />}
            </button>
          </div>
        )}
      </div>
      {error && (
        <p id="composer-error" className="composer__error" role="alert">{error}</p>
      )}
    </div>
  );
}
