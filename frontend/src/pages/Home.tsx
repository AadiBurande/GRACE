/**
 * Home — landing: hero composer over the gradient mesh with a live pipeline
 * illustration, example questions, how the agent works, and corpus stats.
 */

import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { motion } from 'framer-motion';
import {
  ArrowRight, ArrowUpRight, Loader2, Network, Pause, Play, PlayCircle, Search, Shield, TrendingUp, Users,
} from 'lucide-react';
import { listDocuments } from '../api/client';
import type { ToolName } from '../api/types';
import { demoQuestions } from '../fixtures/queryFixture';
import { FIXTURE_QUERY_ID } from '../hooks/useQueryStream';
import { useSubmitQuery } from '../hooks/useSubmitQuery';
import { usePrefersReducedMotion } from '../hooks/usePrefersReducedMotion';
import { QueryIntake } from '../components/QueryIntake/QueryIntake';
import { ToolIcon } from '../components/shared/ToolIcon';
import { GradientMesh } from '../components/ui/primitives';
import { PipelinePreview } from './PipelinePreview';
import './Home.css';

const questionIcons = {
  network: Network,
  users: Users,
  search: Search,
  'trending-up': TrendingUp,
  shield: Shield,
} as const;

const rise = {
  hidden: { opacity: 0, y: 14 },
  show: { opacity: 1, y: 0, transition: { duration: 0.5, ease: [0.22, 1, 0.36, 1] as const } },
};

function ExampleQuestions() {
  const { submit, submitting, error } = useSubmitQuery();
  const [pending, setPending] = useState<string | null>(null);

  return (
    <section className="examples" aria-labelledby="examples-title">
      <div className="examples__head">
        <h2 id="examples-title" className="section-title">Start from a real question</h2>
        <Link to={`/query/${FIXTURE_QUERY_ID}`} className="examples__saved">
          <PlayCircle size={16} /> Open the saved example run
        </Link>
      </div>
      {error && <p className="examples__error" role="alert">{error}</p>}
      <motion.ul
        className="examples__list"
        initial="hidden"
        whileInView="show"
        viewport={{ once: true, margin: '-60px' }}
        transition={{ staggerChildren: 0.06 }}
      >
        {demoQuestions.map((dq) => {
          const Icon = questionIcons[dq.icon];
          const isPending = submitting && pending === dq.question;
          return (
            <motion.li key={dq.label} variants={rise}>
              <button
                type="button"
                className="example"
                disabled={submitting}
                onClick={() => {
                  setPending(dq.question);
                  void submit(dq.question);
                }}
              >
                <span className="example__icon" aria-hidden="true"><Icon size={16} /></span>
                <span className="example__text">
                  <span className="example__label">{dq.label}</span>
                  <span className="example__question">{dq.question}</span>
                </span>
                <span className="example__go" aria-hidden="true">
                  {isPending ? <Loader2 size={16} className="composer__spinner" /> : <ArrowUpRight size={16} />}
                </span>
              </button>
            </motion.li>
          );
        })}
      </motion.ul>
    </section>
  );
}

const steps: Array<{ n: string; title: string; text: string; tools: ToolName[] }> = [
  {
    n: '01',
    title: 'Decompose against the schema',
    text: 'The question is split into sub-questions shaped by what the knowledge graph actually contains, each routed to the tool most likely to answer it.',
    tools: [],
  },
  {
    n: '02',
    title: 'Retrieve, score, escalate',
    text: 'Every tool result is scored for confidence. Below 0.70 the agent escalates to the next tool instead of guessing.',
    tools: ['vector', 'graph', 'vision'],
  },
  {
    n: '03',
    title: 'Cite every claim',
    text: 'The brief is assembled from claims that each resolve to a text chunk, a graph path or a chart. Anything unverifiable is flagged, never hidden.',
    tools: [],
  },
];

function HowItWorks() {
  return (
    <section className="how" aria-labelledby="how-title">
      <h2 id="how-title" className="section-title">How an answer is built</h2>
      <motion.ol
        className="how__steps"
        initial="hidden"
        whileInView="show"
        viewport={{ once: true, margin: '-80px' }}
        transition={{ staggerChildren: 0.12 }}
      >
        <motion.span
          className="how__line"
          aria-hidden="true"
          variants={{ hidden: { scaleX: 0 }, show: { scaleX: 1, transition: { duration: 1.1, ease: [0.65, 0, 0.35, 1] } } }}
        />
        {steps.map((s) => (
          <motion.li key={s.n} className="how__step" variants={rise}>
            <span className="how__n num">{s.n}</span>
            <h3 className="how__title">{s.title}</h3>
            <p className="how__text">{s.text}</p>
            {s.tools.length > 0 && (
              <div className="how__cascade" aria-label="Escalation order">
                {s.tools.map((t, i) => (
                  <span key={t} className="how__tool">
                    <ToolIcon tool={t} size={13} /> {t}
                    {i < s.tools.length - 1 && <ArrowRight size={12} className="how__arrow" aria-hidden="true" />}
                  </span>
                ))}
              </div>
            )}
          </motion.li>
        ))}
      </motion.ol>
    </section>
  );
}

function useCountUp(target: number | null, durationMs = 900) {
  const reduced = usePrefersReducedMotion();
  const [value, setValue] = useState(0);
  useEffect(() => {
    if (target === null || reduced) return;
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / durationMs);
      setValue(Math.round(target * (1 - Math.pow(1 - t, 3))));
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, durationMs, reduced]);
  if (target === null) return null;
  return reduced ? target : value;
}

function Stat({ value, label }: { value: number | null; label: string }) {
  const shown = useCountUp(value);
  return (
    <div className="stat">
      <dt className="stat__label">{label}</dt>
      <dd className="stat__value num">{shown === null ? '—' : shown.toLocaleString()}</dd>
    </div>
  );
}

function CorpusStats() {
  const { data, isError } = useQuery({ queryKey: ['documents'], queryFn: listDocuments, retry: false });
  const filings = data ? data.length : null;
  const companies = data ? new Set(data.map((d) => d.company)).size : null;
  const inGraph = data ? data.filter((d) => d.in_graph).length : null;
  const chunks = data ? data.reduce((sum, d) => sum + (d.child_chunks ?? 0), 0) : null;

  return (
    <section className="corpus" aria-labelledby="corpus-title">
      <div className="corpus__intro">
        <h2 id="corpus-title" className="section-title">The corpus</h2>
        <p className="corpus__text">
          10-K and DEF 14A filings from SEC EDGAR, chunked into a vector index and extracted into a Neo4j knowledge graph.
        </p>
        <Link to="/documents" className="corpus__link">
          Browse the filings <ArrowRight size={14} />
        </Link>
      </div>
      <dl className="corpus__stats">
        <Stat value={filings} label="Filings" />
        <Stat value={companies} label="Companies" />
        <Stat value={inGraph} label="In the knowledge graph" />
        <Stat value={chunks} label="Indexed text chunks" />
      </dl>
      {isError && (
        <p className="corpus__offline">Backend offline — start it to see live corpus numbers.</p>
      )}
    </section>
  );
}

export function Home() {
  const [previewPaused, setPreviewPaused] = useState(false);
  return (
    <div className="home">
      <section className="hero" aria-labelledby="hero-title">
        <GradientMesh />
        <div className="hero__inner">
          <motion.div
            className="hero__copy"
            initial="hidden"
            animate="show"
            transition={{ staggerChildren: 0.08 }}
          >
            <motion.h1 id="hero-title" className="hero__title" variants={rise}>
              Ask the filings. <span className="hero__title-soft">See every step.</span>
            </motion.h1>
            <motion.p className="hero__sub" variants={rise}>
              GRACE splits your question, searches text, graph and charts, escalates when unsure, and cites every claim.
            </motion.p>
            <motion.div variants={rise}>
              <QueryIntake />
            </motion.div>
          </motion.div>
          <motion.div
            className="hero__visual"
            initial={{ opacity: 0, y: 24, rotate: -1 }}
            animate={{ opacity: 1, y: 0, rotate: 0 }}
            transition={{ duration: 0.7, delay: 0.2, ease: [0.22, 1, 0.36, 1] }}
          >
            <PipelinePreview paused={previewPaused} />
            <button
              type="button"
              className="hero__pause"
              aria-pressed={previewPaused}
              onClick={() => setPreviewPaused((p) => !p)}
            >
              {previewPaused ? <Play size={12} /> : <Pause size={12} />}
              {previewPaused ? 'Play animation' : 'Pause animation'}
            </button>
          </motion.div>
        </div>
      </section>

      <div className="home__sections">
        <ExampleQuestions />
        <HowItWorks />
        <CorpusStats />
      </div>

      <footer className="home__footer">
        <span>GRACE · Multimodal Agentic GraphRAG</span>
        <span>Answers come from local models over public SEC filings. Verify before relying on them.</span>
      </footer>
    </div>
  );
}
