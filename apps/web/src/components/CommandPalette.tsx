/**
 * Cmd-K command palette.
 *
 * Modal launcher mounted at the layout level. Opens with ⌘/Ctrl+K and
 * shows a fuzzy-filtered list of navigation actions across the app.
 * Arrow-key navigation, Enter to invoke.
 *
 * Future: integrate with workspace data so users can jump to recent
 * runs / pipelines / deployments by ID. The current version is purely
 * navigation; that's still a major UX upgrade.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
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

  useEffect(() => {
    if (open && inputRef.current) inputRef.current.focus();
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

  return (
    <div
      role="dialog"
      aria-modal
      onClick={() => setOpen(false)}
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(15, 23, 42, 0.55)',
        backdropFilter: 'blur(2px)',
        zIndex: 100,
        display: 'flex',
        alignItems: 'flex-start',
        justifyContent: 'center',
        paddingTop: '12vh',
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{
          width: 'min(560px, 90vw)',
          background: '#FFFFFF',
          borderRadius: 14,
          boxShadow: '0 24px 60px rgba(15, 23, 42, 0.35)',
          overflow: 'hidden',
        }}
      >
        <input
          ref={inputRef}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t('commandPalette.placeholder')}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') {
              e.preventDefault();
              setCursor((c) => Math.min(c + 1, filtered.length - 1));
            } else if (e.key === 'ArrowUp') {
              e.preventDefault();
              setCursor((c) => Math.max(c - 1, 0));
            } else if (e.key === 'Enter') {
              e.preventDefault();
              if (filtered[cursor]) invoke(filtered[cursor]);
            }
          }}
          style={{
            width: '100%',
            padding: '16px 20px',
            border: 'none',
            outline: 'none',
            fontSize: 15,
            borderBottom: '1px solid rgba(148,163,184,0.2)',
            // The dialog body is forced white; without explicit color the
            // input inherits whatever the dark-mode root sets and renders
            // white-on-white, which is what users were typing into.
            color: '#0F172A',
            background: '#FFFFFF',
            caretColor: '#0F172A',
          }}
        />
        <div style={{ maxHeight: 420, overflowY: 'auto' }}>
          {filtered.length === 0 ? (
            <div
              style={{
                padding: 24,
                textAlign: 'center',
                color: '#94A3B8',
                fontSize: 13,
              }}
            >
              {t('commandPalette.noMatches')}
            </div>
          ) : (
            filtered.map((c, i) => (
              <button
                key={c.id}
                onClick={() => invoke(c)}
                onMouseEnter={() => setCursor(i)}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  width: '100%',
                  padding: '10px 20px',
                  border: 'none',
                  textAlign: 'left',
                  background: i === cursor ? 'rgba(91,141,239,0.10)' : 'transparent',
                  cursor: 'pointer',
                  fontSize: 14,
                }}
              >
                <span style={{ color: '#0F172A', fontWeight: 500 }}>{c.label}</span>
                {c.hint && (
                  <span style={{ color: '#94A3B8', fontSize: 12 }}>{c.hint}</span>
                )}
              </button>
            ))
          )}
        </div>
        <div
          style={{
            padding: '8px 20px',
            borderTop: '1px solid rgba(148,163,184,0.15)',
            color: '#64748B',
            fontSize: 11,
            display: 'flex',
            justifyContent: 'space-between',
          }}
        >
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            <ArrowUp size={12} aria-hidden />
            <ArrowDown size={12} aria-hidden />
            <span className="sr-only">{t('commandPalette.upDownSr')}</span>
            {t('commandPalette.toNavigate')}
            <CornerDownLeft size={12} aria-hidden style={{ marginLeft: 8 }} />
            <span className="sr-only">{t('commandPalette.enterSr')}</span>
            {t('commandPalette.toSelect')}
            <span style={{ marginLeft: 8 }}>{t('commandPalette.escToClose')}</span>
          </span>
          <span>⌘K</span>
        </div>
      </div>
    </div>
  );
}
