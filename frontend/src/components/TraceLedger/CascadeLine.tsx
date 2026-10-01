/**
 * CascadeLine — the Confidence Cascade, GRACE's signature element.
 *
 * Vertical flowing line — seismograph / heart-rate readout style.
 * Each tool invocation is a node. Escalations visibly fork.
 * Framer Motion spring on escalation fork nodes.
 */

import { motion, AnimatePresence } from 'framer-motion';
import type { CascadeNode as CascadeNodeType } from '../../store/agentState';
import { CascadeNodeComponent } from './CascadeNode';
import './TraceLedger.css';

interface CascadeLineProps {
  nodes: CascadeNodeType[];
  highlightedSubQuestionId: string | null;
  onNodeClick: (nodeId: string, subQuestionId: string) => void;
  reducedMotion?: boolean;
}

export function CascadeLine({
  nodes,
  highlightedSubQuestionId,
  onNodeClick,
  reducedMotion = false,
}: CascadeLineProps) {
  return (
    <div className="cascade-line" aria-label="Confidence cascade trace">
      <AnimatePresence>
        {nodes.map((node) => {
          const shouldAnimate = !reducedMotion;

          return (
            <motion.div
              key={node.id}
              initial={shouldAnimate ? { opacity: 0, x: node.isEscalation ? -14 : 0, y: node.isEscalation ? 0 : 8, scale: 0.97 } : { opacity: 1 }}
              animate={{ opacity: 1, x: 0, y: 0, scale: 1 }}
              transition={
                shouldAnimate
                  ? node.isEscalation
                    ? { type: 'spring', stiffness: 300, damping: 22, mass: 0.8 }
                    : { duration: 0.35, ease: [0.22, 1, 0.36, 1] }
                  : { duration: 0.1 }
              }
              className={`cascade-line__node-wrap ${node.isEscalation ? 'cascade-line__node-wrap--branch' : ''}`}
            >
              <CascadeNodeComponent
                node={node}
                isHighlighted={node.subQuestionId === highlightedSubQuestionId}
                onClick={() => onNodeClick(node.id, node.subQuestionId)}
              />
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}
