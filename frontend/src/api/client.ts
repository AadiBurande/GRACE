/**
 * GRACE API Client — typed fetch wrapper against the FastAPI backend.
 *
 * All endpoints proxied via Vite dev server: /api/* → http://localhost:8000/*
 */

import type {
  QueryRequest,
  QuerySubmitResponse,
  AgentState,
  QueryTraceResponse,
  QuerySourcesResponse,
  QueryEventsResponse,
  HealthResponse,
  DocumentSummary,
  DocumentDetail,
} from './types';

const BASE_URL = '/api';

class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = 'ApiError';
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, {
    headers: { 'Content-Type': 'application/json', ...options?.headers },
    ...options,
  });

  if (!res.ok) {
    const body = await res.text().catch(() => 'Unknown error');
    throw new ApiError(res.status, `${res.status}: ${body}`);
  }

  return res.json() as Promise<T>;
}

// ── Endpoints ────────────────────────────────────────────────────

export async function submitQuery(question: string): Promise<QuerySubmitResponse> {
  return request<QuerySubmitResponse>('/query', {
    method: 'POST',
    body: JSON.stringify({ question } satisfies QueryRequest),
  });
}

export async function getQueryResult(queryId: string): Promise<AgentState> {
  return request<AgentState>(`/query/${queryId}`);
}

export async function getQueryTrace(queryId: string): Promise<QueryTraceResponse> {
  return request<QueryTraceResponse>(`/query/${queryId}/trace`);
}

export async function getQuerySources(queryId: string): Promise<QuerySourcesResponse> {
  return request<QuerySourcesResponse>(`/query/${queryId}/sources`);
}

export async function getQueryEvents(queryId: string, after = 0): Promise<QueryEventsResponse> {
  return request<QueryEventsResponse>(`/query/${queryId}/events?after=${after}`);
}

export async function getHealth(): Promise<HealthResponse> {
  return request<HealthResponse>('/health');
}

export async function listDocuments(): Promise<DocumentSummary[]> {
  return request<DocumentSummary[]>('/documents');
}

export async function getDocument(documentId: string): Promise<DocumentDetail> {
  return request<DocumentDetail>(`/documents/${documentId}`);
}

export function getStreamUrl(queryId: string, after = 0): string {
  return `${BASE_URL}/query/${queryId}/stream${after > 0 ? `?after=${after}` : ''}`;
}

/** Backend-relative asset URL (e.g. /images/…) → URL through the dev proxy. */
export function apiUrl(path: string): string {
  return `${BASE_URL}${path.startsWith('/') ? path : `/${path}`}`;
}

export { ApiError };
