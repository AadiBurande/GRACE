/**
 * PipelinePreview — the hero's animated product illustration.
 *
 * A miniature, looping re-enactment of a run: decomposition, a vector
 * attempt that scores low, an escalation to the graph, and a cited claim.
 * Purely illustrative (aria-hidden, labelled as such); with reduced motion
 * it shows the final frame only.
 */

import { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import { ArrowRight, CheckCircle2, CornerDownRight, TriangleAlert } from 'lucide-react';
import { usePrefersReducedMotion } from '../hooks/usePrefersReducedMotion';
import { ToolIcon } from '../components/shared/ToolIcon';
import { ConfidenceRing } from '../components/ui/primitives';

const FRAMES = 6;
const FRAME_MS = 1400;

export function PipelinePreview({ paused = false }: { paused?: boolean }) {
  const reduced = usePrefersReducedMotion();
  const [tick, setTick] = useState(0);
  // Reduced motion: hold the final frame
  const frame = reduced ? FRAMES - 1 : tick;

  useEffect(() => {
    if (reduced || paused) return;
    const id = window.setInterval(() => setTick((f) => (f + 1) % (FRAMES + 2)), FRAME_MS);
    return () => window.clearInterval(id);
  }, [reduced, paused]);

  const show = (n: number) => frame >= n;
  const enter = { initial: { opacity: 0, y: 6 }, animate: { opacity: 1, y: 0 }, exit: { opacity: 0 }, transition: { duration: 0.35, ease: [0.22, 1, 0.36, 1] as const } };

  return (
    <div className="preview" aria-hidden="true">
      <div className="preview__chrome">
        <span className="preview__live">
          <span className="preview__live-dot" /> Live run
        </span>
        <span className="preview__label">Illustration</span>
      </div>

      <p className="preview__question">Which foundry makes NVIDIA's GPUs, and what risk does that create?</p>

      <div className="preview__grid">
        <div className="preview__rail">
          <AnimatePresence>
            {show(1) && (
              <motion.div key="sq1" className="preview__sq" {...enter}>
                <ToolIcon tool="graph" size={12} />
                <span>Who manufactures NVIDIA's GPUs?</span>
                {show(4) && <ConfidenceRing state="verified" value={0.86} size={18} />}
              </motion.div>
            )}
            {show(1) && (
              <motion.div key="sq2" className="preview__sq" {...enter} transition={{ ...enter.transition, delay: 0.12 }}>
                <ToolIcon tool="vector" size={12} />
                <span>What supply risks are disclosed?</span>
                {show(5) && <ConfidenceRing state="verified" value={0.78} size={18} />}
              </motion.div>
            )}
          </AnimatePresence>
        </div>

        <div className="preview__trace">
          <AnimatePresence>
            {show(2) && (
              <motion.div key="n1" className="preview__node preview__node--escalate" {...enter}>
                <ToolIcon tool="vector" size={12} />
                <span className="preview__node-name">Vector search</span>
                <span className="preview__score preview__score--escalate"><TriangleAlert size={11} /> 0.52</span>
              </motion.div>
            )}
            {show(3) && (
              <motion.div key="fork" className="preview__fork" {...enter}>
                <CornerDownRight size={12} /> Escalated <ArrowRight size={11} /> graph
              </motion.div>
            )}
            {show(4) && (
              <motion.div key="n2" className="preview__node preview__node--verified" {...enter}>
                <ToolIcon tool="graph" size={12} />
                <span className="preview__node-name">Graph query</span>
                <span className="preview__score preview__score--verified"><CheckCircle2 size={11} /> 0.86</span>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      <div className="preview__brief">
        <AnimatePresence>
          {show(5) ? (
            <motion.p key="claim" className="preview__claim" {...enter}>
              NVIDIA relies on TSMC to fabricate its GPUs, a concentration it lists as a supply-chain risk.
              <span className="preview__cite">E2</span>
              <span className="preview__cite">E4</span>
            </motion.p>
          ) : (
            <motion.div key="skel" className="preview__skeleton" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
              <span /><span />
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  );
}
