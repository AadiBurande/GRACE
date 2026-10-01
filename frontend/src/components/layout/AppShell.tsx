/**
 * AppShell — sidebar navigation + mobile top bar + command palette.
 *
 * Desktop: fixed left sidebar (brand, New question, search, pages, recent
 * queries, theme). Below 960px the sidebar becomes an off-canvas drawer
 * opened from the top bar. Ctrl/⌘+K opens the command palette anywhere.
 */

import { useEffect, useState, type ReactNode } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import {
  FolderOpen, History, Menu, Monitor, Moon, PlayCircle, Plus, Search, Sparkles, Sun, X,
} from 'lucide-react';
import { useQueryHistory } from '../../hooks/useQueryHistory';
import { useTheme, type ThemePreference } from '../../hooks/useTheme';
import { useMediaQuery } from '../../hooks/useMediaQuery';
import { FIXTURE_QUERY_ID } from '../../hooks/useQueryStream';
import { Kbd } from '../ui/primitives';
import { modKeyLabel as modKey } from '../../lib/platform';
import { CommandPalette } from './CommandPalette';
import './AppShell.css';


function BrandMark() {
  return (
    <Link to="/" className="brand" aria-label="GRACE home">
      <span className="brand__mark" aria-hidden="true">G</span>
      <span className="brand__text">
        <span className="brand__name" translate="no">GRACE</span>
        <span className="brand__tag">Agentic GraphRAG</span>
      </span>
    </Link>
  );
}

const themeOptions: Array<{ value: ThemePreference; label: string; icon: ReactNode }> = [
  { value: 'system', label: 'System theme', icon: <Monitor size={14} /> },
  { value: 'light', label: 'Light theme', icon: <Sun size={14} /> },
  { value: 'dark', label: 'Dark theme', icon: <Moon size={14} /> },
];

function ThemeSwitch() {
  const { preference, setPreference } = useTheme();
  return (
    <div className="segmented" role="radiogroup" aria-label="Theme">
      {themeOptions.map((opt) => (
        <button
          key={opt.value}
          type="button"
          role="radio"
          aria-checked={preference === opt.value}
          aria-label={opt.label}
          title={opt.label}
          className="segmented__option"
          onClick={() => setPreference(opt.value)}
        >
          {opt.icon}
        </button>
      ))}
    </div>
  );
}

function Sidebar({ onSearch, onNavigate }: { onSearch: () => void; onNavigate?: () => void }) {
  const { history } = useQueryHistory();
  const navClass = ({ isActive }: { isActive: boolean }) => `sidebar__link ${isActive ? 'sidebar__link--active' : ''}`;

  return (
    <div className="sidebar__inner">
      <div className="sidebar__top">
        <BrandMark />
      </div>

      <div className="sidebar__actions">
        <Link to="/" className="btn btn--primary btn--block" onClick={onNavigate}>
          <Plus size={16} strokeWidth={2.25} />
          New question
        </Link>
        <button type="button" className="sidebar__search" onClick={onSearch}>
          <Search size={15} />
          <span>Search or jump to</span>
          <span className="sidebar__search-keys" aria-hidden="true"><Kbd>{modKey}</Kbd><Kbd>K</Kbd></span>
        </button>
      </div>

      <nav className="sidebar__nav" aria-label="Main">
        <NavLink to="/" end className={navClass} onClick={onNavigate}>
          <Sparkles size={16} /> Ask
        </NavLink>
        <NavLink to="/documents" className={navClass} onClick={onNavigate}>
          <FolderOpen size={16} /> Filings
        </NavLink>
        <NavLink to={`/query/${FIXTURE_QUERY_ID}`} className={navClass} onClick={onNavigate}>
          <PlayCircle size={16} /> Example run
        </NavLink>
      </nav>

      <section className="sidebar__recent" aria-labelledby="recent-title">
        <h2 id="recent-title" className="sidebar__heading">
          <History size={13} /> Recent queries
        </h2>
        {history.length === 0 ? (
          <p className="sidebar__empty">No queries yet. Ask one to start a case file.</p>
        ) : (
          <ul>
            {history.slice(0, 12).map((entry) => (
              <li key={`${entry.id}-${entry.at}`}>
                <NavLink to={`/query/${entry.id}`} className={navClass} onClick={onNavigate} title={entry.question}>
                  <span className="sidebar__recent-text">{entry.question}</span>
                </NavLink>
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="sidebar__footer">
        <span className="sidebar__footer-label">Theme</span>
        <ThemeSwitch />
      </div>
    </div>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const location = useLocation();
  const isNarrow = useMediaQuery('(max-width: 959px)');

  // Ctrl/⌘+K toggles the palette from anywhere
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((o) => !o);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // Close the mobile drawer on navigation (including back/forward)…
  const [lastPath, setLastPath] = useState(location.pathname);
  if (location.pathname !== lastPath) {
    setLastPath(location.pathname);
    setDrawerOpen(false);
  }
  // …and with Escape
  useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setDrawerOpen(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [drawerOpen]);

  return (
    <div className="shell">
      <a href="#main" className="skip-link">Skip to content</a>

      <aside
        className={`sidebar ${drawerOpen ? 'sidebar--open' : ''}`}
        aria-label="Sidebar"
        // Off-canvas on narrow screens: keep it out of the tab order until opened
        inert={isNarrow && !drawerOpen}
      >
        <button
          type="button"
          className="icon-btn sidebar__close"
          aria-label="Close menu"
          onClick={() => setDrawerOpen(false)}
        >
          <X size={18} />
        </button>
        <Sidebar onSearch={() => setPaletteOpen(true)} onNavigate={() => setDrawerOpen(false)} />
      </aside>
      {drawerOpen && <div className="sidebar__scrim" onClick={() => setDrawerOpen(false)} aria-hidden="true" />}

      <header className="topbar">
        <button type="button" className="icon-btn" aria-label="Open menu" aria-expanded={drawerOpen} onClick={() => setDrawerOpen(true)}>
          <Menu size={20} />
        </button>
        <BrandMark />
        <button type="button" className="icon-btn" aria-label="Search or jump to" onClick={() => setPaletteOpen(true)}>
          <Search size={18} />
        </button>
      </header>

      <main id="main" className="shell__main" tabIndex={-1}>
        {children}
      </main>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} />
    </div>
  );
}
