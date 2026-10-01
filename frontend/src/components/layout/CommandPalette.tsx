/**
 * CommandPalette — Ctrl/⌘+K launcher.
 *
 * Type to ask GRACE a new question, jump to a page or a recent query, or
 * switch theme. Combobox + listbox pattern: arrows move, Enter runs, Esc
 * closes and focus returns to where it was.
 */

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { AnimatePresence, motion } from 'framer-motion';
import {
  ArrowRight, CornerDownLeft, FolderOpen, History, Monitor, Moon, PlayCircle, Search, Sparkles, Sun,
} from 'lucide-react';
import { useQueryHistory } from '../../hooks/useQueryHistory';
import { useSubmitQuery } from '../../hooks/useSubmitQuery';
import { useTheme, type ThemePreference } from '../../hooks/useTheme';
import { FIXTURE_QUERY_ID } from '../../hooks/useQueryStream';
import { Kbd } from '../ui/primitives';
import './CommandPalette.css';

interface Command {
  id: string;
  group: string;
  label: string;
  hint?: string;
  icon: ReactNode;
  run: () => void;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
}

export function CommandPalette({ open, onClose }: CommandPaletteProps) {
  return (
    <AnimatePresence>
      {open && <PaletteDialog onClose={onClose} />}
    </AnimatePresence>
  );
}

function PaletteDialog({ onClose }: { onClose: () => void }) {
  const [text, setText] = useState('');
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const navigate = useNavigate();
  const { history } = useQueryHistory();
  const { submit, submitting, error } = useSubmitQuery();
  const { setPreference } = useTheme();

  // Focus the input on open; return focus on close
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    inputRef.current?.focus();
    return () => previous?.focus?.();
  }, []);

  const commands = useMemo<Command[]>(() => {
    const go = (path: string) => () => {
      navigate(path);
      onClose();
    };
    const theme = (pref: ThemePreference) => () => {
      setPreference(pref);
      onClose();
    };
    const q = text.trim().toLowerCase();
    const matches = (label: string) => !q || label.toLowerCase().includes(q);

    const list: Command[] = [];
    if (text.trim().length >= 3) {
      list.push({
        id: 'ask',
        group: 'Ask',
        label: `Ask GRACE: “${text.trim()}”`,
        icon: <Sparkles size={16} />,
        run: () => void submit(text).then(onClose),
      });
    }
    const pages: Command[] = [
      { id: 'home', group: 'Go to', label: 'Home — ask a question', icon: <Search size={16} />, run: go('/') },
      { id: 'docs', group: 'Go to', label: 'Filings', icon: <FolderOpen size={16} />, run: go('/documents') },
      { id: 'example', group: 'Go to', label: 'Saved example run', hint: 'No backend needed', icon: <PlayCircle size={16} />, run: go(`/query/${FIXTURE_QUERY_ID}`) },
    ];
    list.push(...pages.filter((c) => matches(c.label)));
    list.push(
      ...history
        .filter((h) => matches(h.question))
        .slice(0, 6)
        .map<Command>((h) => ({
          id: `recent-${h.id}-${h.at}`,
          group: 'Recent queries',
          label: h.question,
          icon: <History size={16} />,
          run: go(`/query/${h.id}`),
        })),
    );
    const themes: Command[] = [
      { id: 'theme-system', group: 'Theme', label: 'Use system theme', icon: <Monitor size={16} />, run: theme('system') },
      { id: 'theme-light', group: 'Theme', label: 'Use light theme', icon: <Sun size={16} />, run: theme('light') },
      { id: 'theme-dark', group: 'Theme', label: 'Use dark theme', icon: <Moon size={16} />, run: theme('dark') },
    ];
    list.push(...themes.filter((c) => matches(c.label)));
    return list;
  }, [text, history, navigate, onClose, setPreference, submit]);

  const activeIndex = Math.min(active, Math.max(commands.length - 1, 0));

  useEffect(() => {
    listRef.current
      ?.querySelector(`[data-index="${activeIndex}"]`)
      ?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex]);

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActive((activeIndex + 1) % Math.max(commands.length, 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((activeIndex - 1 + commands.length) % Math.max(commands.length, 1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      commands[activeIndex]?.run();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      onClose();
    } else if (e.key === 'Tab') {
      e.preventDefault(); // single focus stop: the input
    }
  };

  let lastGroup = '';

  return (
    <motion.div
      className="palette__backdrop"
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.15 }}
      onMouseDown={onClose}
    >
      <motion.div
        className="palette"
        role="dialog"
        aria-modal="true"
        aria-label="Command palette"
        initial={{ opacity: 0, y: -8, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        exit={{ opacity: 0, y: -6, scale: 0.98 }}
        transition={{ type: 'spring', stiffness: 420, damping: 32 }}
        onMouseDown={(e) => e.stopPropagation()}
      >
        <div className="palette__input-row">
          <Search size={18} aria-hidden="true" />
          <input
            ref={inputRef}
            className="palette__input"
            placeholder="Ask a question or jump to…"
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setActive(0);
            }}
            onKeyDown={onKeyDown}
            role="combobox"
            aria-expanded="true"
            aria-controls="palette-list"
            aria-activedescendant={commands[activeIndex] ? `palette-${commands[activeIndex].id}` : undefined}
            aria-label="Command"
            autoComplete="off"
            spellCheck={false}
          />
          <Kbd>Esc</Kbd>
        </div>

        {error && <p className="palette__error" role="alert">{error}</p>}

        <ul id="palette-list" ref={listRef} className="palette__list" role="listbox" aria-label="Commands">
          {commands.length === 0 && <li className="palette__empty">No matches. Type at least 3 characters to ask it as a question.</li>}
          {commands.map((cmd, i) => {
            const header = cmd.group !== lastGroup ? cmd.group : null;
            lastGroup = cmd.group;
            return (
              <li key={cmd.id} role="presentation">
                {header && <div className="palette__group" role="presentation">{header}</div>}
                <div
                  id={`palette-${cmd.id}`}
                  role="option"
                  aria-selected={i === activeIndex}
                  data-index={i}
                  className={`palette__item ${i === activeIndex ? 'palette__item--active' : ''}`}
                  onMouseMove={() => setActive(i)}
                  onClick={() => cmd.run()}
                >
                  <span className="palette__item-icon">{cmd.icon}</span>
                  <span className="palette__item-label">{cmd.label}</span>
                  {cmd.hint && <span className="palette__item-hint">{cmd.hint}</span>}
                  {i === activeIndex && (
                    <span className="palette__item-enter" aria-hidden="true">
                      {cmd.id === 'ask' && submitting ? '…' : <CornerDownLeft size={14} />}
                    </span>
                  )}
                </div>
              </li>
            );
          })}
        </ul>

        <div className="palette__footer" aria-hidden="true">
          <span><Kbd>↑</Kbd><Kbd>↓</Kbd> move</span>
          <span><Kbd>↵</Kbd> run</span>
          <span className="palette__footer-right">GRACE <ArrowRight size={12} /> command menu</span>
        </div>
      </motion.div>
    </motion.div>
  );
}
