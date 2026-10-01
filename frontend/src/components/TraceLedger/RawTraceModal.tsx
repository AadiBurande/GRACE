/**
 * RawTraceModal — "View raw trace" dialog.
 *
 * Shows the ground-truth execution log (GET /query/{id}/trace: schema used,
 * decomposition, every tool call, escalations) as formatted JSON. This is
 * the unprocessed log, not the UI-shaped cascade.
 */

import { useEffect, useRef } from 'react';
import { X } from 'lucide-react';
import './RawTraceModal.css';

interface RawTraceModalProps {
  isOpen: boolean;
  onClose: () => void;
  queryId: string | null;
  payload: unknown;
  loading?: boolean;
  error?: string | null;
}

export function RawTraceModal({ isOpen, onClose, queryId, payload, loading = false, error = null }: RawTraceModalProps) {
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!isOpen) return;
    const previouslyFocused = document.activeElement as HTMLElement | null;
    closeRef.current?.focus();
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
      // Single focusable control in the dialog: keep focus on it
      if (e.key === 'Tab') {
        e.preventDefault();
        closeRef.current?.focus();
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => {
      window.removeEventListener('keydown', handleKey);
      previouslyFocused?.focus();
    };
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  let body: string;
  if (loading) body = 'Loading the raw trace…';
  else if (error) body = `Couldn't load the raw trace: ${error}`;
  else body = JSON.stringify(payload, null, 2);

  return (
    <div className="raw-trace__backdrop" onClick={onClose}>
      <div
        className="raw-trace"
        role="dialog"
        aria-modal="true"
        aria-labelledby="raw-trace-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="raw-trace__header">
          <h2 id="raw-trace-title" className="raw-trace__title">Raw trace · {queryId}</h2>
          <button ref={closeRef} className="raw-trace__close" onClick={onClose} aria-label="Close raw trace">
            <X size={18} />
          </button>
        </div>
        <pre className="raw-trace__body" tabIndex={-1}>{body}</pre>
      </div>
    </div>
  );
}
