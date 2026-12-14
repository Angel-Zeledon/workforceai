/**
 * Ctrl/Cmd-K command palette.
 *
 * Modal launcher mounted by the shell. Its entries come from the route
 * registry (`src/nav/routes.ts`): the nav items of the current level, every
 * other page reachable with the ids in hand (project pages at project level,
 * workspace pages and Settings sections, account, platform admin for
 * superusers), and the projects of the current workspace. Arrow-key
 * navigation, Enter to invoke. Follows the ARIA combobox pattern: the input
 * owns focus (`aria-activedescendant` points at the highlighted option), the
 * results are a `listbox`, a polite live region announces the result count,
 * and focus returns to the opener on close.
 */
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { useNavigate } from 'react-router-dom';
import { ArrowDown, ArrowUp, CornerDownLeft } from 'lucide-react';
import { projectsApi } from '@/api/endpoints';
import { useAuthStore } from '@/state/auth';
import type { NavLevel } from '@/nav/routes';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { currentLanguage, setLanguage } from '@/i18n';
import { signOut } from '@/state/session';
import { useUIPrefs } from '@/state/uiPrefs';
import { buildActionCommands, buildCommands, entityCommands, type Command, type PaletteContext } from '@/components/CommandPalette.helpers';
import { loadRecents, pushRecent } from '@/components/lineage/entityRecents';
import { useEntitySearch } from '@/hooks/useEntitySearch';

function fuzzyMatch(query: string, target: string): number {
  // Simple subsequence-match score: lower = better; -1 = no match.
  if (!query) return 0;
  const q = query.toLowerCase();
  const t = target.toLowerCase();
  // A literal substring always beats a scattered subsequence (more keywords must not blur ranking).
  const at = t.indexOf(q);
  if (at >= 0) return at / 10_000;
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

export type CommandPaletteProps = Partial<Omit<PaletteContext, 'isSuperuser' | 'projects'>>;

export function CommandPalette({ wsId, projectId, workspaceName, projectName, ...props }: CommandPaletteProps) {
  const level: NavLevel = props.level ?? (projectId ? 'project' : wsId ? 'workspace' : 'global');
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

  const { t: tn } = useTranslation('nav');
  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId!),
    enabled: open && !!wsId,
    staleTime: 30_000,
  });
  const { canWrite, isAdmin: isWorkspaceAdmin } = useWorkspaceAccess(open ? wsId : undefined);
  const theme = useUIPrefs((s) => s.theme);
  const setTheme = useUIPrefs((s) => s.setTheme);
  const language = currentLanguage();
  const commands = useMemo<Command[]>(
    () => [
      ...buildCommands(
        { level, wsId, projectId, workspaceName, projectName, isSuperuser, isWorkspaceAdmin, projects: projects.data },
        tn,
      ),
      ...buildActionCommands(
        { wsId, canWrite, theme, language, signOut: () => void signOut(), setTheme, setLanguage: (l) => void setLanguage(l) },
        tn,
      ),
    ],
    [level, wsId, projectId, workspaceName, projectName, isSuperuser, isWorkspaceAdmin, projects.data, tn, canWrite, theme, setTheme, language],
  );

  // Entities of the workspace (data, models, runs, notebooks, dashboards, agents...): searched on the
  // server as you type, and the ones opened last while the box is empty.
  const { t: te } = useTranslation('entities');
  const entitySearch = useEntitySearch(wsId, query, { enabled: open, limit: 24, perKind: 4 });
  const [recentsTick, setRecentsTick] = useState(0);
  const entities = useMemo<Command[]>(() => {
    const label = {
      kind: (k: string) => te(`kinds.${k}`, { defaultValue: k }),
      group: (g: string) => te(`groups.${g}`, { defaultValue: g }),
    };
    if (query.trim()) return entityCommands(entitySearch.hits, label);
    if (!wsId || !open) return [];
    void recentsTick;
    return loadRecents(wsId)
      .filter((r) => !!r.url)
      .map((r) => ({
        id: `recent:${r.kind}:${r.id}`,
        label: r.label,
        hint: label.kind(r.kind),
        to: r.url!,
        section: te('palette.recent'),
        entity: r,
      }));
  }, [query, entitySearch.hits, wsId, open, te, recentsTick]);

  const filtered = useMemo(() => {
    const pages = !query
      ? commands
      : commands
          .map((c) => {
            const text = [c.label, c.hint, c.keywords].filter(Boolean).join(' ');
            const score = fuzzyMatch(query, text);
            return { c, score };
          })
          .filter((x) => x.score >= 0)
          .sort((a, b) => a.score - b.score)
          .map((x) => x.c);
    // Recents lead the empty palette; entity hits follow the pages that match what was typed.
    return query ? [...pages, ...entities] : [...entities, ...pages];
  }, [commands, entities, query]);

  useEffect(() => {
    setCursor((c) => Math.min(c, Math.max(0, filtered.length - 1)));
  }, [filtered]);

  if (!open) return null;

  const invoke = (c: Command) => {
    setOpen(false);
    if (c.entity && wsId) {
      pushRecent(wsId, c.entity);
      setRecentsTick((n) => n + 1);
    }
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
              <div key={c.id} role="presentation">
                {c.section && c.section !== filtered[i - 1]?.section && (
                  <div
                    aria-hidden
                    className="px-5 pb-1 pt-2.5 text-[11px] font-semibold uppercase tracking-wide text-ink-500 dark:text-ink-400"
                  >
                    {c.section}
                  </div>
                )}
              <div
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
              </div>
            ))
          )}
        </div>
        {entitySearch.loading && (
          <div className="px-5 pb-2 text-xs text-ink-500 dark:text-ink-400">{te('palette.searching')}</div>
        )}
        {entitySearch.truncated && (
          <div className="px-5 pb-2 text-xs text-ink-500 dark:text-ink-400">{te('palette.truncated')}</div>
        )}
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
          <span aria-hidden>{tn('searchShortcut')}</span>
        </div>
      </div>
    </div>
  );
}
