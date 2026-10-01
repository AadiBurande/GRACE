/**
 * Small presentational primitives shared across pages.
 * Styles live in ./ui.css.
 */

import type { ReactNode } from 'react';
import { Check, X } from 'lucide-react';

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="kbd">{children}</kbd>;
}

/** Stripe-style atmospheric mesh. Decorative only — reserved for hero moments. */
export function GradientMesh() {
  return (
    <div className="mesh" aria-hidden="true">
      <div className="mesh__band">
        <span className="mesh__blob" />
        <span className="mesh__blob" />
        <span className="mesh__blob" />
        <span className="mesh__blob" />
        <span className="mesh__blob" />
      </div>
      <div className="mesh__grain" />
      <div className="mesh__fade" />
    </div>
  );
}

interface ConfidenceRingProps {
  /** 0–1; omitted while running / pending. */
  value?: number;
  state: 'verified' | 'escalate' | 'flagged' | 'running' | 'pending';
  size?: number;
  showLabel?: boolean;
}

/** Circular confidence gauge. Decorative: the score is always also shown as text nearby. */
export function ConfidenceRing({ value, state, size = 28, showLabel = false }: ConfidenceRingProps) {
  const stroke = size >= 36 ? 3 : 2.5;
  const r = (size - stroke) / 2;
  const c = 2 * Math.PI * r;
  const fraction = state === 'running' ? 0.28 : state === 'pending' ? 0 : Math.max(0, Math.min(1, value ?? 0));
  return (
    <span className={`confidence-ring confidence-ring--${state}`} style={{ width: size, height: size }} aria-hidden="true">
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle className="confidence-ring__track" cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} />
        <circle
          className="confidence-ring__value"
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - fraction)}
        />
      </svg>
      {showLabel && value !== undefined && state !== 'running' && (
        <span className="confidence-ring__label">{Math.round(value * 100)}</span>
      )}
    </span>
  );
}

export interface Step {
  key: string;
  label: string;
}

/** Horizontal phase indicator. `activeIndex` = current step; `-1` before start. */
export function StepProgress({
  steps,
  activeIndex,
  complete,
  errorAt,
  label,
}: {
  steps: Step[];
  activeIndex: number;
  complete?: boolean;
  errorAt?: number | null;
  label: string;
}) {
  return (
    <ol className="steps" aria-label={label}>
      {steps.map((step, i) => {
        const isError = errorAt === i;
        const done = complete || i < activeIndex;
        const active = !complete && !isError && i === activeIndex;
        const cls = isError ? 'steps__item--error' : done ? 'steps__item--done' : active ? 'steps__item--active' : '';
        return (
          <li key={step.key} className="contents">
            {i > 0 && <span className={`steps__sep ${done || active ? 'steps__sep--done' : ''}`} aria-hidden="true" />}
            <span className={`steps__item ${cls}`} aria-current={active ? 'step' : undefined}>
              <span className="steps__marker" aria-hidden="true">
                {isError ? <X size={11} strokeWidth={3} /> : done ? <Check size={11} strokeWidth={3} /> : null}
              </span>
              {step.label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function EmptyState({
  icon,
  title,
  children,
}: {
  icon: ReactNode;
  title?: string;
  children?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <span className="empty-state__icon" aria-hidden="true">{icon}</span>
      {title && <p className="empty-state__title">{title}</p>}
      {children}
    </div>
  );
}
