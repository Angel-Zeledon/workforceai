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
import type { TFunction } from 'i18next';
import { ArrowDown, ArrowUp, CornerDownLeft } from 'lucide-react';
import { projectsApi } from '@/api/endpoints';
import type { Project } from '@/api/types';
import { useAuthStore } from '@/state/auth';
import { hrefFor } from '@/nav/resolve';
import { navItemsFor, routeById, ROUTES, SETTINGS_NAV, type NavLevel, type RouteDef } from '@/nav/routes';

export interface Command {
  id: string;
  label: string;
  hint?: string;
  to?: string;
  action?: () => void;
  keywords?: string;
}

/** Extra search words per route (English; matched, never shown). */
const KEYWORDS: Record<string, string> = {
  'workspace.data': 'datasets data sources upload files',
  'workspace.models': 'registry register promote rollback versions',
  'workspace.approvals': 'gate sign off promote governance',
  'workspace.lineage': 'provenance graph dag',
  'workspace.deployments': 'endpoints serving',
  'workspace.monitoring': 'monitoring alerts latency health',
  'workspace.drift': 'monitoring data quality distribution shift',
  'workspace.connections': 'postgres s3 database backend credentials',
  'workspace.secrets': 'password api key credentials',
  'workspace.git': 'github gitlab yaml repository',
  'workspace.llm': 'llm ai provider keys assistant',
  'workspace.schedules': 'schedules cron retrain automation',
  'workspace.billing': 'billing usage plan limits',
  'workspace.useCases': 'templates gallery examples',
  'project.pipelines': 'pipeline studio train',
  'project.quickTrain': 'wizard experiment new train quick',
  'project.runs': 'runs experiments leaderboard results',
  'account.apiKeys': 'token credential',
  'admin.queues': 'worker gpu cpu depth',
  'admin.audit': 'audit log events',
};

/** Pages that only redirect or are a parametrised duplicate: never listed. */
const SKIP = new Set(['workspace.home', 'workspace.settingsSection']);

function paramsOf(r: RouteDef): string[] {
  return [...r.path.matchAll(/:(\w+)/g)].map((m) => m[1]!);
}

export interface PaletteContext {
  level: NavLevel;
  wsId?: string;
  projectId?: string;
  workspaceName?: string;
  projectName?: string;
  isSuperuser: boolean;
  projects?: readonly Pick<Project, 'id' | 'name'>[];
}

/** The palette entries for a context, in display order (pure: tested directly). */
export function buildCommands(ctx: PaletteContext, t: TFunction<'nav'>): Command[] {
  const { wsId, projectId } = ctx;
  const ids = { wsId, projectId };
  const crumb = (key: string) => t(`crumbs.${key}` as 'crumbs.data');
  const out: Command[] = [];
  const seen = new Set<string>();
  const push = (c: Command) => {
    if (!c.to || seen.has(c.to)) return;
    seen.add(c.to);
    out.push(c);
  };
  const levelHint = (r: RouteDef): string | undefined => {
    if (r.parent) {
      const p = routeById(r.parent);
      if (typeof p.crumb === 'string') return crumb(p.crumb);
    }
    if (paramsOf(r).includes('projectId')) return ctx.projectName ?? crumb('project');
    if (r.level === 'account') return crumb('account');
    if (r.level === 'admin') return crumb('platformAdmin');
    if (paramsOf(r).includes('wsId')) return ctx.workspaceName ?? crumb('workspace');
    return undefined;
  };

  // 1. The nav of the current level, then Settings.
  for (const item of [...navItemsFor(ctx.level), ...(wsId ? [SETTINGS_NAV] : [])]) {
    const r = routeById(item.routeId);
    push({
      id: r.id,
      label: t(`sections.${item.label}`),
      hint: paramsOf(r).includes('projectId') || ctx.level === 'project' ? ctx.projectName : ctx.workspaceName,
      to: hrefFor(r, ids, ctx.level),
      keywords: KEYWORDS[r.id],
    });
  }

  // 2. Every other page the ids in hand can open (static labels only).
  const groups: RouteDef[][] = [[], [], []];
  for (const r of ROUTES) {
    if (SKIP.has(r.id) || r.level === 'public' || typeof r.crumb !== 'string') continue;
    if (r.level === 'admin' && !ctx.isSuperuser) continue;
    const need = paramsOf(r);
    if (need.some((p) => p !== 'wsId' && p !== 'projectId')) continue;
    if (need.includes('projectId') && !projectId) continue;
    if (need.includes('wsId') && !wsId) continue;
    groups[need.includes('projectId') ? 0 : need.includes('wsId') ? 1 : 2]!.push(r);
  }
  for (const r of groups.flat()) {
    const lvl: NavLevel = projectId && (r.level === 'auto' || r.level === 'project') ? 'project' : 'workspace';
    push({
      id: r.id,
      label: crumb(r.crumb as string),
      hint: levelHint(r),
      to: hrefFor(r, ids, lvl),
      keywords: KEYWORDS[r.id],
    });
  }

  // 3. Jump to another project of this workspace.
  for (const p of ctx.projects ?? []) {
    if (!wsId || p.id === projectId) continue;
    push({
      id: `project:${p.id}`,
      label: p.name,
      hint: t('palette.project'),
      to: `/workspaces/${wsId}/projects/${p.id}`,
      keywords: 'project open switch',
    });
  }
  return out;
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

export type CommandPaletteProps = Omit<PaletteContext, 'isSuperuser' | 'projects'>;

export function CommandPalette({ level, wsId, projectId, workspaceName, projectName }: CommandPaletteProps) {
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
  const commands = useMemo<Command[]>(
    () =>
      buildCommands(
        { level, wsId, projectId, workspaceName, projectName, isSuperuser, projects: projects.data },
        tn,
      ),
    [level, wsId, projectId, workspaceName, projectName, isSuperuser, projects.data, tn],
  );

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
