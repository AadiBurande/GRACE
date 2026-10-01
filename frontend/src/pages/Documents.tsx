/**
 * Documents — browse the ingested filings (/documents, /documents/:id).
 *
 * A searchable, filterable card grid backed by GET /documents, and a detail
 * view backed by GET /documents/{id} with detected sections and assets.
 */

import { useMemo } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { motion } from 'framer-motion';
import {
  ArrowLeft, ArrowUpRight, CalendarDays, Database, ExternalLink, FileText, Image, Layers, Network, Search, ServerOff,
} from 'lucide-react';
import { apiUrl, getDocument, listDocuments } from '../api/client';
import type { DocumentSummary } from '../api/types';
import { EmptyState } from '../components/ui/primitives';
import { Skeleton } from '../components/shared/Skeleton';
import './Documents.css';

function StatusFlags({ doc }: { doc: DocumentSummary }) {
  return (
    <span className="docs__flags">
      <span className={`docs__flag ${doc.ingested ? 'docs__flag--on' : ''}`}>
        <Database size={11} aria-hidden="true" />
        {doc.ingested ? 'Indexed' : 'Not indexed'}
      </span>
      <span className={`docs__flag ${doc.in_graph ? 'docs__flag--on' : ''}`}>
        <Network size={11} aria-hidden="true" />
        {doc.in_graph ? 'In graph' : 'Not in graph'}
      </span>
    </span>
  );
}

type StatusFilter = 'all' | 'graph' | 'indexed';

export function Documents() {
  const { data, isLoading, error } = useQuery({ queryKey: ['documents'], queryFn: listDocuments });
  // Filters live in the URL (?type=10-K&status=graph&company=…&q=…) so a filtered view is shareable
  const [params, setParams] = useSearchParams();
  const company = params.get('company') ?? 'all';
  const filingType = params.get('type') ?? 'all';
  const statusParam = params.get('status');
  const status: StatusFilter = statusParam === 'graph' || statusParam === 'indexed' ? statusParam : 'all';
  const search = params.get('q') ?? '';
  const setParam = (key: string, value: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (!value || value === 'all') next.delete(key);
        else next.set(key, value);
        return next;
      },
      { replace: true },
    );
  const setCompany = (v: string) => setParam('company', v);
  const setFilingType = (v: string) => setParam('type', v);
  const setStatus = (v: StatusFilter) => setParam('status', v);
  const setSearch = (v: string) => setParam('q', v);

  const companies = useMemo(() => [...new Set((data ?? []).map((d) => d.company))].sort(), [data]);
  const filingTypes = useMemo(() => [...new Set((data ?? []).map((d) => d.filing_type))].sort(), [data]);
  const term = search.trim().toLowerCase();
  const filtered = (data ?? []).filter(
    (d) =>
      (company === 'all' || d.company === company) &&
      (filingType === 'all' || d.filing_type === filingType) &&
      (status === 'all' || (status === 'graph' ? d.in_graph : d.ingested)) &&
      (!term || `${d.company} ${d.ticker} ${d.filing_type} ${d.fiscal_year}`.toLowerCase().includes(term)),
  );

  return (
    <div className="page docs">
      <header className="docs__header">
        <div>
          <h1 className="page-title">Filings</h1>
          <p className="page-lede">
            The SEC filings GRACE answers from. Indexed filings are searchable as text; filings in the graph also
            contribute entities and relationships.
          </p>
        </div>
        {data && (
          <dl className="docs__totals">
            <div><dt>Filings</dt><dd className="num">{data.length}</dd></div>
            <div><dt>Indexed</dt><dd className="num">{data.filter((d) => d.ingested).length}</dd></div>
            <div><dt>In graph</dt><dd className="num">{data.filter((d) => d.in_graph).length}</dd></div>
          </dl>
        )}
      </header>

      {isLoading && (
        <div className="docs__grid" aria-label="Loading filings">
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} height="148px" />)}
        </div>
      )}

      {error && (
        <div className="card docs__offline" role="alert">
          <EmptyState icon={<ServerOff size={18} />} title="Couldn't load the filings list">
            <p>{error.message}. Is the backend running on port 8000?</p>
          </EmptyState>
        </div>
      )}

      {data && (
        <>
          <div className="docs__toolbar">
            <label className="docs__search">
              <Search size={15} aria-hidden="true" />
              <span className="sr-only">Search filings</span>
              <input
                type="search"
                name="filing-search"
                autoComplete="off"
                spellCheck={false}
                placeholder="Search company, ticker, year…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>

            <div className="docs__chips" role="group" aria-label="Filing type">
              {['all', ...filingTypes].map((t) => (
                <button
                  key={t}
                  type="button"
                  className="chip"
                  aria-pressed={filingType === t}
                  onClick={() => setFilingType(t)}
                >
                  {t === 'all' ? 'All types' : t}
                </button>
              ))}
            </div>

            <div className="docs__chips" role="group" aria-label="Status">
              {([['all', 'Any status'], ['indexed', 'Indexed'], ['graph', 'In graph']] as const).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  className="chip"
                  aria-pressed={status === value}
                  onClick={() => setStatus(value)}
                >
                  {label}
                </button>
              ))}
            </div>

            <label className="docs__select">
              <span className="sr-only">Company</span>
              <select value={company} onChange={(e) => setCompany(e.target.value)}>
                <option value="all">All companies</option>
                {companies.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </label>
          </div>

          <p className="docs__count num" role="status">
            {filtered.length} of {data.length} filings
          </p>

          {filtered.length === 0 ? (
            <div className="card">
              <EmptyState icon={<Search size={18} />} title="No filings match">
                <p>Try a different search or clear a filter.</p>
                <button
                  type="button"
                  className="btn btn--secondary btn--sm"
                  onClick={() => setParams({}, { replace: true })}
                >
                  Clear filters
                </button>
              </EmptyState>
            </div>
          ) : (
            <motion.ul
              className="docs__grid"
              initial="hidden"
              animate="show"
              transition={{ staggerChildren: 0.025 }}
            >
              {filtered.map((doc) => (
                <motion.li
                  key={doc.document_id}
                  variants={{ hidden: { opacity: 0, y: 8 }, show: { opacity: 1, y: 0 } }}
                  transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
                >
                  <Link to={`/documents/${doc.document_id}`} className="doc-card">
                    <span className="doc-card__top">
                      <span className="doc-card__ticker" translate="no">{doc.ticker}</span>
                      <span className="doc-card__type">{doc.filing_type}</span>
                      <ArrowUpRight size={16} className="doc-card__go" aria-hidden="true" />
                    </span>
                    <span className="doc-card__company">{doc.company}</span>
                    <span className="doc-card__meta num">
                      <span><CalendarDays size={12} aria-hidden="true" /> FY{doc.fiscal_year}{doc.filing_date ? ` · filed ${doc.filing_date}` : ''}</span>
                      <span><Layers size={12} aria-hidden="true" /> {doc.child_chunks ?? '—'} chunks</span>
                    </span>
                    <StatusFlags doc={doc} />
                  </Link>
                </motion.li>
              ))}
            </motion.ul>
          )}
        </>
      )}
    </div>
  );
}

export function DocumentDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { data, isLoading, error } = useQuery({
    queryKey: ['document', id],
    queryFn: () => getDocument(id!),
    enabled: !!id,
  });

  return (
    <div className="page docs">
      <Link to="/documents" className="docs__back">
        <ArrowLeft size={14} /> All filings
      </Link>

      {isLoading && (
        <div className="docs__detail-loading" aria-label="Loading filing">
          <Skeleton height="40px" width="50%" />
          <Skeleton height="120px" />
        </div>
      )}
      {error && (
        <div className="card docs__offline" role="alert">
          <EmptyState icon={<ServerOff size={18} />} title="Couldn't load this filing">
            <p>{error.message}</p>
          </EmptyState>
        </div>
      )}

      {data && (
        <>
          <header className="docs__detail-head">
            <div className="docs__detail-title">
              <span className="doc-card__ticker" translate="no">{data.ticker}</span>
              <h1 className="page-title">{data.company}</h1>
              <p className="docs__detail-sub num">{data.filing_type} · fiscal year {data.fiscal_year}</p>
            </div>
            <a href={data.source_url} target="_blank" rel="noreferrer" className="btn btn--secondary">
              View on SEC EDGAR <ExternalLink size={14} />
            </a>
          </header>
          <StatusFlags doc={data} />

          <dl className="docs__meta">
            <div><dt>Document ID</dt><dd className="mono" translate="no">{data.document_id}</dd></div>
            <div><dt>Filed</dt><dd className="num">{data.filing_date ?? '—'}</dd></div>
            <div><dt>Accession</dt><dd className="mono">{data.accession_number}</dd></div>
            <div>
              <dt>Chunks</dt>
              <dd className="num">{data.parent_chunks ?? '—'} parent / {data.child_chunks ?? '—'} child</dd>
            </div>
            {data.total_pages !== null && <div><dt>Pages</dt><dd className="num">{data.total_pages}</dd></div>}
          </dl>

          <div className="docs__detail-grid">
            <section aria-labelledby="sections-title">
              <h2 id="sections-title" className="docs__subtitle">
                <FileText size={16} aria-hidden="true" /> Detected sections
              </h2>
              {data.sections.length ? (
                <ol className="docs__sections">
                  {data.sections.map((s) => <li key={s}>{s}</li>)}
                </ol>
              ) : (
                <p className="docs__muted">No sections were detected for this filing.</p>
              )}
            </section>

            <section aria-labelledby="assets-title">
              <h2 id="assets-title" className="docs__subtitle">
                <Image size={16} aria-hidden="true" /> Charts and figures
              </h2>
              {data.assets.length ? (
                <div className="docs__assets">
                  {data.assets.map((a) => (
                    <figure key={a.asset_id} className="docs__asset">
                      {a.image_url ? (
                        <img src={apiUrl(a.image_url)} alt={a.caption || `${a.asset_type} on page ${a.page_number}`} loading="lazy" />
                      ) : (
                        <div className="docs__asset-missing">Image file missing</div>
                      )}
                      <figcaption>
                        <span className="mono">{a.asset_type} · p.{a.page_number}</span>
                        {a.caption && <span>{a.caption}</span>}
                      </figcaption>
                    </figure>
                  ))}
                </div>
              ) : (
                <p className="docs__muted">
                  No charts were extracted. This filing was ingested from HTML, and chart extraction only runs on PDFs.
                </p>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
