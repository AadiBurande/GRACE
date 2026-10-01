/**
 * useQueryHistory — local history of submitted queries (localStorage).
 *
 * There is no backend history endpoint, so this is per-browser only.
 * Storage can be unavailable (private mode, blocked site data), so every
 * access is guarded and the hook degrades to an empty history.
 */

import { useCallback, useEffect, useState } from 'react';

export interface QueryHistoryEntry {
  id: string;
  question: string;
  at: string;
}

const STORAGE_KEY = 'grace.queryHistory';
const MAX_ENTRIES = 10;
// Same-tab broadcast so every hook instance (e.g. the header menu) stays in sync.
const CHANGE_EVENT = 'grace:query-history';

function readHistory(): QueryHistoryEntry[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? (parsed as QueryHistoryEntry[]) : [];
  } catch {
    return [];
  }
}

function writeHistory(entries: QueryHistoryEntry[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(entries));
  } catch {
    // Storage unavailable — history simply isn't persisted.
  }
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

export function useQueryHistory() {
  const [history, setHistory] = useState<QueryHistoryEntry[]>(readHistory);

  useEffect(() => {
    const sync = () => setHistory(readHistory());
    window.addEventListener(CHANGE_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(CHANGE_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);

  const addEntry = useCallback((id: string, question: string) => {
    const entry: QueryHistoryEntry = { id, question, at: new Date().toISOString() };
    const next = [entry, ...readHistory().filter((e) => e.question !== question)].slice(0, MAX_ENTRIES);
    writeHistory(next);
  }, []);

  return { history, addEntry };
}
