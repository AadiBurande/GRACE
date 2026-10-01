/**
 * LiveRegion — visually hidden aria-live announcer.
 *
 * Screen readers read `message` whenever it changes. Used by the
 * Trace Ledger to announce new cascade nodes and escalations.
 */

interface LiveRegionProps {
  message: string;
  politeness?: 'polite' | 'assertive';
}

export function LiveRegion({ message, politeness = 'polite' }: LiveRegionProps) {
  return (
    <div className="sr-only" aria-live={politeness} aria-atomic="true" role="status">
      {message}
    </div>
  );
}
