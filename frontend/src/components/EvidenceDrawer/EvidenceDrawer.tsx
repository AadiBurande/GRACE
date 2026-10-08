/**
 * EvidenceDrawer — shows the exact sources behind a claim.
 *
 * Three content variants based on source_type:
 *   - Chunk: paper card with the source excerpt, document / section / pages
 *   - Graph path: hand-built SVG of the traversed path, the result rows, and the Cypher
 *   - Chart: the cropped asset image (click to zoom) with its citation
 *
 * Esc and the close button dismiss it. On narrow screens it is a bottom
 * sheet and traps focus while pinned open.
 */

import { useEffect, useRef, useState } from 'react';
import { X, FileText, GitBranch, Image, ChevronRight, Eye, Pin } from 'lucide-react';
import type { SourceReference, Claim } from '../../api/types';
import { isClaimVerified } from '../../api/types';
import { apiUrl } from '../../api/client';
import './EvidenceDrawer.css';

interface EvidenceDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  claim: Claim | null;
  claimIndex: number | null;
  /** Resolved source records for the whole query. */
  records: SourceReference[];
  /** Source text keyed by source_id, for records that don't carry their own text. */
  evidenceText: Record<string, string>;
  /** Move focus into the drawer on open (pinned by click, not hover previews). */
  autoFocus?: boolean;
  /** Pinned by a click (vs. a hover preview) — shown in the header. */
  pinned?: boolean;
  /** Source records are still being fetched. */
  loading?: boolean;
  /** Fetching source records failed. */
  loadError?: string | null;
}

const FOCUSABLE = 'button, a[href], [tabindex]:not([tabindex="-1"])';

/** Records a claim cites: its evidence IDs (live) and source IDs (fixture). */
function resolveRecords(claim: Claim, records: SourceReference[]): SourceReference[] {
  const ids = [...(claim.evidence_ids ?? []), ...claim.source_ids];
  const seen = new Set<string>();
  const out: SourceReference[] = [];
  for (const id of ids) {
    const record = records.find((r) => r.source_id === id);
    if (record && !seen.has(record.source_id)) {
      seen.add(record.source_id);
      out.push(record);
    }
  }
  return out;
}

export function EvidenceDrawer({
  isOpen,
  onClose,
  claim,
  claimIndex,
  records,
  evidenceText,
  autoFocus = false,
  pinned = false,
  loading = false,
  loadError = null,
}: EvidenceDrawerProps) {
  const drawerRef = useRef<HTMLElement>(null);

  // Esc key closes
  useEffect(() => {
    if (!isOpen) return;
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleEsc);
    return () => window.removeEventListener('keydown', handleEsc);
  }, [isOpen, onClose]);

  // Move focus into the drawer when it is pinned open
  useEffect(() => {
    if (isOpen && autoFocus && drawerRef.current) {
      drawerRef.current.querySelector<HTMLElement>(FOCUSABLE)?.focus();
    }
  }, [isOpen, autoFocus, claimIndex]);

  // Slide-over / bottom sheet (below 1600px): keep Tab inside the drawer while pinned
  useEffect(() => {
    if (!isOpen || !autoFocus) return;
    const handleTab = (e: KeyboardEvent) => {
      if (e.key !== 'Tab' || !window.matchMedia('(max-width: 1599px)').matches) return;
      const focusables = drawerRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE);
      if (!focusables || focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      } else if (!drawerRef.current?.contains(document.activeElement)) {
        e.preventDefault();
        first.focus();
      }
    };
    window.addEventListener('keydown', handleTab);
    return () => window.removeEventListener('keydown', handleTab);
  }, [isOpen, autoFocus]);

  if (!isOpen || !claim) return null;

  const sourceRecords = resolveRecords(claim, records);
  const verified = isClaimVerified(claim);

  return (
    <aside
      className={`evidence-drawer ${isOpen ? 'evidence-drawer--open' : ''}`}
      ref={drawerRef}
      aria-label="Evidence drawer"
    >
      <div className="evidence-drawer__header">
        <div className="evidence-drawer__heading">
          <h3 className="evidence-drawer__title">
            Evidence · Claim {claimIndex !== null ? claimIndex + 1 : ''}
          </h3>
          <span className={`chip ${pinned ? 'chip--primary' : ''}`}>
            {pinned ? <Pin size={11} /> : <Eye size={11} />}
            {pinned ? 'Pinned' : 'Preview'}
          </span>
        </div>
        <button
          className="evidence-drawer__close"
          onClick={onClose}
          aria-label="Close evidence drawer"
        >
          <X size={18} />
        </button>
      </div>

      <div className="evidence-drawer__body">
        <blockquote className="evidence-drawer__claim">{claim.claim}</blockquote>

        {!verified && (claim.validation_notes?.length ? (
          <div className="evidence-drawer__no-source">
            <p>The cited source doesn't fully support this claim.</p>
            <ul className="evidence-drawer__notes">
              {claim.validation_notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
            <p className="evidence-drawer__no-source-detail">
              The source it cites is shown below — check it before relying on the claim.
            </p>
          </div>
        ) : (
          <div className="evidence-drawer__no-source">
            <p>No verifiable source found for this claim.</p>
            <p className="evidence-drawer__no-source-detail">
              Couldn't verify this claim against a source — showing it as unverified.
            </p>
          </div>
        ))}

        {verified && sourceRecords.length === 0 && (
          <div className="evidence-drawer__no-source">
            {loading ? (
              <p>Loading sources…</p>
            ) : loadError ? (
              <>
                <p>Couldn't load the sources for this query.</p>
                <p className="evidence-drawer__no-source-detail">{loadError}</p>
              </>
            ) : (
              <>
                <p>No source record matches this claim's citations.</p>
                <p className="evidence-drawer__no-source-detail">
                  Couldn't verify this claim against a source — showing it as unverified.
                </p>
              </>
            )}
          </div>
        )}

        {sourceRecords.map((record) => (
          <div key={record.source_id} className="evidence-drawer__card">
            {record.source_type === 'text_chunk' && (
              <ChunkView record={record} text={record.text || evidenceText[record.source_id]} />
            )}
            {record.source_type === 'graph_relationship' && (
              <CypherPathView record={record} />
            )}
            {record.source_type === 'chart' && (
              <ChartView record={record} />
            )}
          </div>
        ))}
      </div>
    </aside>
  );
}

// ── Chunk View ───────────────────────────────────────────────────

function pageLabel(record: SourceReference): string {
  if (record.page_end && record.page_end !== record.page) return `pp.${record.page}–${record.page_end}`;
  return `p.${record.page}`;
}

function ChunkView({ record, text }: { record: SourceReference; text?: string }) {
  return (
    <div className="evidence-chunk">
      <div className="evidence-chunk__header">
        <FileText size={14} />
        <span className="evidence-chunk__doc">{record.document_id}</span>
        <ChevronRight size={12} />
        <span className="evidence-chunk__meta">{pageLabel(record)}</span>
        {record.filing_type && <span className="evidence-chunk__meta">{record.filing_type}</span>}
      </div>
      {record.section && <div className="evidence-chunk__section">{record.section}</div>}
      <div className="evidence-chunk__body">
        <p className="evidence-chunk__text">{text || 'Evidence text not available.'}</p>
      </div>
      <div className="evidence-chunk__footer">
        <span className="evidence-chunk__id">{record.source_id}</span>
        {record.chunk_id && (
          <span className="evidence-chunk__chunk-id">{record.chunk_id}</span>
        )}
        {record.similarity !== undefined && record.similarity > 0 && (
          <span className="evidence-chunk__chunk-id">similarity {record.similarity.toFixed(2)}</span>
        )}
      </div>
    </div>
  );
}

// ── Cypher Path View ─────────────────────────────────────────────

function truncate(label: string, max = 20): string {
  return label.length > max ? `${label.slice(0, max - 1)}…` : label;
}

function CypherPathView({ record }: { record: SourceReference }) {
  const nodeIds = record.node_ids ?? [];
  const rel = record.relationship || 'RELATED_TO';
  const rows = record.rows ?? [];
  const hasTemporal = Boolean(record.valid_from || record.valid_to);

  return (
    <div className="evidence-graph">
      <div className="evidence-graph__header">
        <GitBranch size={14} />
        <span className="evidence-graph__label">Graph traversal</span>
      </div>

      {nodeIds.length >= 2 && (
        <div className="evidence-graph__path">
          <svg viewBox="0 0 400 60" className="evidence-graph__svg" role="img"
            aria-label={`${nodeIds[0]} ${rel} ${nodeIds[1]}`}>
            <title>{`${nodeIds[0]} —${rel}→ ${nodeIds[1]}`}</title>
            <rect x="10" y="15" width="120" height="30" rx="6" className="evidence-graph__node" />
            <text x="70" y="35" textAnchor="middle" className="evidence-graph__node-label">
              {truncate(nodeIds[0])}
            </text>
            <line x1="130" y1="30" x2="250" y2="30" className="evidence-graph__edge" />
            <polygon points="246,25 256,30 246,35" className="evidence-graph__arrow" />
            <text x="190" y="22" textAnchor="middle" className="evidence-graph__rel-label">
              {truncate(rel, 18)}
            </text>
            <rect x="260" y="15" width="130" height="30" rx="6" className="evidence-graph__node" />
            <text x="325" y="35" textAnchor="middle" className="evidence-graph__node-label">
              {truncate(nodeIds[1])}
            </text>
          </svg>
        </div>
      )}

      {hasTemporal && (
        <p className="evidence-graph__temporal">
          Reported in filings from {record.valid_from ?? '?'}{' '}
          {record.valid_through
            ? `through ${record.valid_through}`
            : `to ${record.valid_to ?? 'the latest filing'}`}
        </p>
      )}

      {rows.length > 0 ? (
        <ol className="evidence-graph__rows" aria-label="Graph query results">
          {rows.slice(0, 15).map((row, i) => (
            <li key={i}>
              {Object.entries(row).map(([key, value]) => (
                <span key={key} className="evidence-graph__field">
                  <span className="evidence-graph__field-key">{key}</span> {value}
                </span>
              ))}
            </li>
          ))}
        </ol>
      ) : (
        record.text && <p className="evidence-graph__raw">{record.text}</p>
      )}

      {record.cypher && (
        <details className="evidence-graph__cypher">
          <summary>Cypher query</summary>
          <pre>{record.cypher}</pre>
        </details>
      )}

      <div className="evidence-graph__footer">
        <span className="evidence-graph__id">{record.source_id}</span>
      </div>
    </div>
  );
}

// ── Chart View ───────────────────────────────────────────────────

function ChartView({ record }: { record: SourceReference }) {
  const [zoomed, setZoomed] = useState(false);
  const src = record.image_url ? apiUrl(record.image_url) : null;

  return (
    <div className="evidence-chart">
      <div className="evidence-chart__header">
        <Image size={14} />
        <span className="evidence-chart__label">Chart / figure</span>
      </div>
      <div className="evidence-chart__body">
        {src ? (
          <button
            className={`evidence-chart__image-btn ${zoomed ? 'evidence-chart__image-btn--zoomed' : ''}`}
            onClick={() => setZoomed((z) => !z)}
            aria-label={zoomed ? 'Shrink chart' : 'Zoom chart'}
          >
            <img src={src} alt={`Chart ${record.asset_id ?? ''} from ${record.document_id}, page ${record.page}`} />
          </button>
        ) : (
          <div className="evidence-chart__placeholder">
            <Image size={32} />
            <p>Chart asset: {record.asset_id || 'unknown'}</p>
            <p className="evidence-chart__meta">No image file was extracted for this asset.</p>
          </div>
        )}
        <p className="evidence-chart__meta">
          {record.document_id} · p.{record.page}
        </p>
      </div>
      <div className="evidence-chart__footer">
        <span className="evidence-chart__id">{record.source_id}</span>
      </div>
    </div>
  );
}
