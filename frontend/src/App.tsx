import { lazy, Suspense } from 'react';
import { Link, Route, Routes } from 'react-router-dom';
import { MotionConfig } from 'framer-motion';
import { Compass } from 'lucide-react';
import { AppShell } from './components/layout/AppShell';
import { Home } from './pages/Home';
import { FIXTURE_QUERY_ID } from './hooks/useQueryStream';
import './App.css';

// Route-level code splitting: the landing page loads first, the rest on demand
const QueryWorkspace = lazy(() => import('./pages/QueryWorkspace').then((m) => ({ default: m.QueryWorkspace })));
const Documents = lazy(() => import('./pages/Documents').then((m) => ({ default: m.Documents })));
const DocumentDetailPage = lazy(() => import('./pages/Documents').then((m) => ({ default: m.DocumentDetailPage })));

function NotFound() {
  return (
    <div className="not-found">
      <span className="not-found__icon" aria-hidden="true"><Compass size={22} /></span>
      <p className="not-found__code num">404</p>
      <h1 className="not-found__title">This page isn't part of the case file</h1>
      <p className="not-found__text">The link may be mistyped, or the page was moved.</p>
      <div className="not-found__actions">
        <Link to="/" className="btn btn--primary">Ask a question</Link>
        <Link to={`/query/${FIXTURE_QUERY_ID}`} className="btn btn--ghost">Open the example run</Link>
      </div>
    </div>
  );
}

function App() {
  return (
    // Framer Motion honours the OS reduced-motion setting everywhere
    <MotionConfig reducedMotion="user">
      <AppShell>
        <Suspense fallback={<div className="route-loading" aria-busy="true" />}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/query/:id" element={<QueryWorkspace />} />
            <Route path="/documents" element={<Documents />} />
            <Route path="/documents/:id" element={<DocumentDetailPage />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Suspense>
      </AppShell>
    </MotionConfig>
  );
}

export default App;
