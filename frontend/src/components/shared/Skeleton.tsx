/**
 * Skeleton — static placeholder block for the connecting state.
 *
 * No shimmer animation: the motion budget is reserved for the cascade.
 */

interface SkeletonProps {
  width?: string;
  height?: string;
  className?: string;
}

export function Skeleton({ width = '100%', height = '14px', className = '' }: SkeletonProps) {
  return <div className={`skeleton ${className}`} style={{ width, height }} aria-hidden="true" />;
}
