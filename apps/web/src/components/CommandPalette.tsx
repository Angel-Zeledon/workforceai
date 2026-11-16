/**
 * Cmd-K command palette.
 *
 * Modal launcher mounted at the layout level. Opens with ⌘/Ctrl+K and
 * shows a fuzzy-filtered list of navigation actions across the app.
 * Arrow-key navigation, Enter to invoke. Follows the ARIA combobox
 * pattern: the input owns focus (`aria-activedescendant` points at the
 * highlighted option), the results are a `listbox`, a polite live region
 * announces the result count, and focus returns to the opener on close.
 *
 * Future: integrate with workspace data so users can jump to recent
 * runs / pipelines / deployments by ID. The current version is purely
 * navigation; that's still a major UX upgrade.
 */

import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { ArrowDown, ArrowUp, CornerDownLeft } from 'lucide-react';
import { useAuthStore } from '@/state/auth';

interface Command {
  id: string;
  label: string;
  hint?: string;
  to?: string;
  action?: () => void;
  keywords?: string;
}

function fuzzyMatch(query: string, target: string): number {
  // Simple subsequence-match score: lower = better; -1 = no match.
  if (!query) return 0;
  const q = query.toLowerCase();
  const t = target.toLowerCase();
  let score = 0;
  let qi = 0;
  for (let i = 0; i < t.length && qi < q.length; i++) {
    if (t[i] === q[qi]) {
      score += i;
      qi += 1;
    }
  }
  return qi === q.length ? score : -1;
}

export function CommandPalette({ wsId }: { wsId?: string }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [cursor, setCursor] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const listId = useId();
  const optionId = (i: number) => `${listId}-opt-${i}`;
  const navigate = useNavigate();
  const { t } = useTranslation();
  // Installation-admin pages (audit log, queues) are superuser-only on the API.
  const isSuperuser = useAuthStore((s) => s.user?.is_superuser === true);

  // Toggle on ⌘/Ctrl-K.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setOpen((v) => !v);
        setQuery('');
        setCursor(0);
      } else if (e.key === 'Escape' && open) {
        setOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  // Focus the input on open; give focus back to whatever had it on close.
  useEffect(() => {
    if (!open) return;
    const active = document.activeElement;
    openerRef.current = active instanceof HTMLElement && active !== document.body ? active : null;
    inputRef.current?.focus();
    return () => {
      const opener = openerRef.current;
      if (opener && opener.isConnected) opener.focus();
    };
  }, [open]);

  const commands = useMemo<Command[]>(() => {
    const list: Command[] = [
      {
        id: 'home',
        label: t('items.workspaces', { ns: 'nav' }),
        hint: t('commandPalette.commands.workspacesHint'),
        to: '/',
      },
      {
        id: 'apikeys',
        label: t('items.apiKeys', { ns: 'nav' }),
        hint: t('commandPalette.commands.apiKeysHint'),
        to: '/account/api-keys',
        keywords: 'token credential',
      },
    ];
    if (isSuperuser) {
      list.push(
        {
          id: 'audit',
          label: t('items.auditLog', { ns: 'nav' }),
          hint: t('commandPalette.commands.auditHint'),
          to: '/admin/audit',
        },
        {
          id: 'queues',
          label: t('items.queues', { ns: 'nav' }),
          hint: t('commandPalette.commands.queuesHint'),
          to: '/admin/queues',
          keywords: 'worker depth gpu cpu',
        },
      );
    }
    if (wsId) {
      list.unshift(
        {
          id: 'ws-home',
          label: t('commandPalette.commands.wsHome'),
          hint: t('commandPalette.commands.wsHomeHint'),
          to: `/workspaces/${wsId}/home`,
          keywords: 'overview cockpit',
        },
        {
          id: 'ws-detail',
          label: t('commandPalette.commands.wsDetail'),
          to: `/workspaces/${wsId}`,
        },
        {
          id: 'drift',
          label: t('commandPalette.commands.drift'),
          hint: t('commandPalette.commands.driftHint'),
          to: `/workspaces/${wsId}/drift`,
          keywords: 'monitoring data quality',
        },
        {
          id: 'models',
          label: t('items.modelRegistry', { ns: 'nav' }),
          hint: t('commandPalette.commands.modelsHint'),
          to: `/workspaces/${wsId}/models`,
          keywords: 'register promote rollback pipeline versions',
        },
        {
          id: 'deployments',
          label: t('items.deployments', { ns: 'nav' }),
          to: `/workspaces/${wsId}/deployments`,
        },
        {
          id: 'monitoring',
          label: t('items.monitoring', { ns: 'nav' }),
          hint: t('commandPalette.commands.monitoringHint'),
          to: `/workspaces/${wsId}/monitoring`,
          keywords: 'alerts slack email latency',
        },
        {
          id: 'lineage',
          label: t('commandPalette.commands.lineage'),
          hint: t('commandPalette.commands.lineageHint'),
          to: `/workspaces/${wsId}/lineage`,
          keywords: 'provenance graph dag',
        },
        {
          id: 'approvals',
          label: t('items.approvals', { ns: 'nav' }),
          hint: t('commandPalette.commands.approvalsHint'),
          to: `/workspaces/${wsId}/approvals`,
          keywords: 'gate sign off promote',
        },
        {
          id: 'connections',
          label: t('items.connections', { ns: 'nav' }),
          hint: t('commandPalette.commands.connectionsHint'),
          to: `/workspaces/${wsId}/connections`,
          keywords: 'postgres backend credentials',
        },
        {
          id: 'secrets',
          label: t('items.secrets', { ns: 'nav' }),
          hint: t('commandPalette.commands.secretsHint'),
          to: `/workspaces/${wsId}/secrets`,
          keywords: 'password api key pat',
        },
        {
          id: 'git',
          label: t('commandPalette.commands.git'),
          hint: t('commandPalette.commands.gitHint'),
          to: `/workspaces/${wsId}/git`,
          keywords: 'github gitlab publish yaml',
        },
        {
          id: 'llm',
          label: t('items.llmSettings', { ns: 'nav' }),
          hint: t('commandPalette.commands.llmHint'),
          to: `/workspaces/${wsId}/llm`,
        },
        {
          id: 'members',
          label: t('commandPalette.commands.members'),
          to: `/workspaces/${wsId}/members`,
        },
      );
    }
    return list;
  }, [wsId, t, isSuperuser]);

  const filtered = useMemo(() => {
    if (!query) return commands;
    return commands
      .map((c) => {
        const text = [c.label, c.hint, c.keywords].filter(Boolean).join(' ');
        const score = fuzzyMatch(query, text);
        return { c, score };
      })
      .filter((x) => x.score >= 0)
      .sort((a, b) => a.score - b.score)
      .map((x) => x.c);
  }, [commands, query]);

  useEffect(() => {
    setCursor((c) => Math.min(c, Math.max(0, filtered.length - 1)));
  }, [filtered]);

  if (!open) return null;

  const invoke = (c: Command) => {
    setOpen(false);
    if (c.to) navigate(c.to);
    if (c.action) c.action();
  };

  const active = filtered[cursor];

  return (
    <div
      onClick={() => setOpen(false)}
      className="fixed inset-0 z-[100] flex items-start justify-center bg-ink-950/55 backdrop-blur-[2px] pt-[12vh] px-4"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t('commandPalette.label')}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-[560px] overflow-hidden rounded-[14px] border border-ink-200 bg-white shadow-soft-3 dark:border-ink-800 dark:bg-ink-900"
      >
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t('commandPalette.placeholder')}
          role="combobox"
          aria-label={t('commandPalette.inputAria')}
          aria-autocomplete="list"
          aria-expanded={filtered.length > 0}
          aria-controls={listId}
          aria-activedescendant={active ? optionId(cursor) : undefined}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') {
              e.preventDefault();
              setCursor((c) => Math.min(c + 1, filtered.length - 1));
            } else if (e.key === 'ArrowUp') {
              e.preventDefault();
              setCursor((c) => Math.max(c - 1, 0));
            } else if (e.key === 'Home' && e.ctrlKey) {
              e.preventDefault();
              setCursor(0);
            } else if (e.key === 'End' && e.ctrlKey) {
              e.preventDefault();
              setCursor(Math.max(0, filtered.length - 1));
            } else if (e.key === 'Enter') {
              e.preventDefault();
              if (active) invoke(active);
            } else if (e.key === 'Escape') {
              // Close only the palette, not a dialog open underneath it.
              e.preventDefault();
              e.stopPropagation();
              setOpen(false);
            } else if (e.key === 'Tab') {
              // The input is the only focus stop: keep focus inside the modal.
              e.preventDefault();
            }
          }}
          className="block w-full border-0 border-b border-ink-200 bg-white px-5 py-4 text-[15px] text-ink-900 caret-ink-900 placeholder-ink-500 outline-none focus:outline-none dark:border-ink-800 dark:bg-ink-900 dark:text-ink-50 dark:caret-ink-50 dark:placeholder-ink-400"
        />
        <div
          id={listId}
          role="listbox"
          aria-label={t('commandPalette.resultsLabel')}
          className="max-h-[420px] overflow-y-auto"
        >
          {filtered.length === 0 ? (
            <div className="p-6 text-center text-[13px] text-ink-500 dark:text-ink-400">
              {t('commandPalette.noMatches')}
            </div>
          ) : (
            filtered.map((c, i) => (
              <div
                key={c.id}
                id={optionId(i)}
                role="option"
                aria-selected={i === cursor}
                // Keep focus in the input when an option is clicked.
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => invoke(c)}
                onMouseEnter={() => setCursor(i)}
                className={`flex w-full cursor-pointer items-center justify-between gap-3 px-5 py-2.5 text-left text-sm ${
                  i === cursor ? 'bg-accent-50 dark:bg-accent-500/15' : ''
                }`}
              >
                <span className="font-medium text-ink-900 dark:text-ink-50">{c.label}</span>
                {c.hint && (
                  <span className="truncate text-xs text-ink-500 dark:text-ink-400">{c.hint}</span>
                )}
              </div>
            ))
          )}
        </div>
        <div role="status" className="sr-only">
          {t('commandPalette.resultCount', { count: filtered.length })}
        </div>
        <div className="flex justify-between border-t border-ink-200 px-5 py-2 text-[11px] text-ink-500 dark:border-ink-800 dark:text-ink-400">
          <span className="inline-flex items-center gap-1">
            <ArrowUp size={12} aria-hidden />
            <ArrowDown size={12} aria-hidden />
            <span className="sr-only">{t('commandPalette.upDownSr')}</span>
            {t('commandPalette.toNavigate')}
            <CornerDownLeft size={12} aria-hidden className="ml-2" />
            <span className="sr-only">{t('commandPalette.enterSr')}</span>
            {t('commandPalette.toSelect')}
            <span className="ml-2">{t('commandPalette.escToClose')}</span>
          </span>
          <span aria-hidden>⌘K</span>
        </div>
      </div>
    </div>
  );
}
