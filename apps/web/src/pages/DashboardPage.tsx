/**
 * /workspaces/:wsId/dashboards/:dashboardId: view a dashboard with its global filters; writers edit the
 * document (panels, filters), save it as a new version, restore older versions and create read-only links.
 */
import { AccessButton } from '@/components/access/AccessPanel';
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ArrowDown, ArrowUp, Pencil, Plus, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsApi } from '@/api/endpoints';
import type { DashboardFilterDef, DashboardPanelSpec, DashboardSpec, RenderFilters } from '@/api/dashboardTypes';
import { PanelDialog } from '@/components/dashboards/PanelDialog';
import { PanelView } from '@/components/dashboards/PanelView';
import { ShareDialog } from '@/components/dashboards/ShareDialog';
import { VersionsDialog } from '@/components/dashboards/VersionsDialog';
import { buildFilters, MAX_PANELS, movePanel, slugId } from '@/components/dashboards/dashboards.helpers';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { PageHeader } from '@/components/ui/PageHeader';
import { AskDataScienceButton } from '@/components/requests/AskDataScienceButton';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';

interface FilterState {
  from: string;
  to: string;
  lastDays: string;
  values: Record<string, string>;
}
const NO_FILTERS: FilterState = { from: '', to: '', lastDays: '', values: {} };
const INPUT = 'input w-full';

export function DashboardPage() {
  const { t, i18n } = useTranslation('dashboards');
  const { t: tc } = useTranslation('common');
  const { wsId = '', dashboardId = '' } = useParams<{ wsId: string; dashboardId: string }>();
  const [search, setSearch] = useSearchParams();
  const { canWrite } = useWorkspaceAccess(wsId);
  const qc = useQueryClient();
  const [editing, setEditing] = useState(search.get('edit') === '1');
  const [draft, setDraft] = useState<DashboardSpec | null>(null);
  const [panelEdit, setPanelEdit] = useState<{ panel: DashboardPanelSpec | null } | null>(null);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [state, setState] = useState<FilterState>(NO_FILTERS);
  const [applied, setApplied] = useState<RenderFilters>({});
  const [notice, setNotice] = useState<string | null>(null);

  const detail = useQuery({ queryKey: ['dashboard', dashboardId], queryFn: () => dashboardsApi.get(dashboardId), enabled: !!dashboardId });
  const version = detail.data?.current_version;
  const render = useQuery({
    queryKey: ['dashboard-render', dashboardId, version, applied],
    queryFn: () => dashboardsApi.render(dashboardId, applied),
    enabled: !!dashboardId && version !== undefined,
  });

  useEffect(() => {
    if (detail.data) setDraft(detail.data.spec);
  }, [detail.data]);

  const spec = draft ?? detail.data?.spec ?? null;
  const dirty = useMemo(
    () => (detail.data && draft ? JSON.stringify(detail.data.spec) !== JSON.stringify(draft) : false),
    [detail.data, draft],
  );
  const writable = canWrite;
  const showEditor = editing && writable;

  const save = useMutation({
    mutationFn: () => dashboardsApi.save(dashboardId, draft as DashboardSpec, detail.data?.current_version ?? 1),
    onSuccess: (d) => {
      qc.setQueryData(['dashboard', dashboardId], d);
      void qc.invalidateQueries({ queryKey: ['dashboards', wsId] });
      void qc.invalidateQueries({ queryKey: ['dashboard-versions', dashboardId] });
      setNotice(t('saved', { version: d.current_version }));
    },
  });

  const setEditMode = (on: boolean) => {
    setEditing(on);
    const next = new URLSearchParams(search);
    if (on) next.set('edit', '1');
    else next.delete('edit');
    setSearch(next, { replace: true });
  };
  const change = (patch: Partial<DashboardSpec>) => {
    setNotice(null);
    setDraft((d) => (d ? { ...d, ...patch } : d));
  };
  const setFilters = (filters: DashboardFilterDef[]) => change({ filters });
  const renderedById = new Map((render.data?.panels ?? []).map((p) => [p.id, p]));
  const defs = render.data?.filter_defs ?? detail.data?.spec.filters ?? [];

  if (detail.isLoading) return <p className="text-sm text-ink-500">{tc('states.loading')}</p>;
  if (detail.isError || !detail.data || !spec) {
    return <RetryErrorCard error={detail.error} onRetry={() => void detail.refetch()} />;
  }

  const addPanel = (panel: DashboardPanelSpec) => {
    const exists = spec.panels.some((p) => p.id === panel.id);
    change({ panels: exists ? spec.panels.map((p) => (p.id === panel.id ? panel : p)) : [...spec.panels, panel] });
    setPanelEdit(null);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title={spec.title}
        meta={
          <span className="inline-flex flex-wrap items-center gap-x-3">
            <Link to={`/workspaces/${wsId}/dashboards`} className="text-accent-700 hover:underline dark:text-accent-400">
              {t('back')}
            </Link>
            <span className="text-ink-500">{t('versionLine', { version: detail.data.current_version })}</span>
            {render.data ? <span className="text-xs text-ink-400">{t('lastRender', { ms: render.data.elapsed_ms })}</span> : null}
          </span>
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className="btn-secondary" onClick={() => void render.refetch()}>
              {t('refresh')}
            </button>
            <AskDataScienceButton wsId={wsId} context={{ kind: 'dashboard', id: dashboardId, name: spec.title }} />
            <AccessButton wsId={wsId} kind="dashboard" resourceId={dashboardId} />
            <span className="inline-flex items-center gap-1">
              <button type="button" className="btn-secondary" onClick={() => setVersionsOpen(true)}>
                {t('versions')}
              </button>
              <HelpTip id="data.dashboardVersions" />
            </span>
            <span className="inline-flex items-center gap-1">
              <button type="button" className="btn-secondary" onClick={() => setShareOpen(true)}>
                {t('share')}
              </button>
              <HelpTip id="data.dashboardShare" />
            </span>
            {writable ? (
              <button type="button" className="btn-secondary inline-flex items-center gap-1.5" onClick={() => setEditMode(!editing)}>
                <Pencil className="h-4 w-4" aria-hidden />
                {editing ? t('done') : t('edit')}
              </button>
            ) : null}
          </div>
        }
      />

      {spec.description ? <p className="text-sm text-ink-600 dark:text-ink-300">{spec.description}</p> : null}

      {defs.length > 0 ? (
        <form
          aria-label={t('filtersTitle')}
          className="card flex flex-wrap items-end gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            setApplied(buildFilters(defs, state));
          }}
        >
          {defs.map((f) =>
            f.type === 'date_range' ? (
              <fieldset key={f.id} className="flex flex-wrap items-end gap-2">
                <legend className="mb-1 inline-flex items-center gap-1 text-sm font-medium">{f.label || t('filterDate')}</legend>
                <div className="text-sm">
                  <HelpLabel htmlFor={`f-days-${f.id}`} help="data.dashboardLastDays">
                    {t('filterLastDays')}
                  </HelpLabel>
                  <input id={`f-days-${f.id}`} className="input w-24" inputMode="numeric" value={state.lastDays} onChange={(e) => setState({ ...state, lastDays: e.target.value })} />
                </div>
                <div className="text-sm">
                  <HelpLabel htmlFor={`f-from-${f.id}`} help="data.dashboardFrom">
                    {t('filterFrom')}
                  </HelpLabel>
                  <input id={`f-from-${f.id}`} type="date" className="input" value={state.from} onChange={(e) => setState({ ...state, from: e.target.value, lastDays: '' })} />
                </div>
                <div className="text-sm">
                  <HelpLabel htmlFor={`f-to-${f.id}`} help="data.dashboardTo">
                    {t('filterTo')}
                  </HelpLabel>
                  <input id={`f-to-${f.id}`} type="date" className="input" value={state.to} onChange={(e) => setState({ ...state, to: e.target.value, lastDays: '' })} />
                </div>
              </fieldset>
            ) : (
              <div key={f.id} className="text-sm">
                <HelpLabel htmlFor={`f-cat-${f.id}`} help="data.dashboardCategoryFilter">
                  {t('filterValues', { label: f.label })}
                </HelpLabel>
                <input
                  id={`f-cat-${f.id}`}
                  className="input w-56"
                  value={state.values[f.id] ?? ''}
                  onChange={(e) => setState({ ...state, values: { ...state.values, [f.id]: e.target.value } })}
                />
              </div>
            ),
          )}
          <button type="submit" className="btn-primary">
            {t('apply')}
          </button>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => {
              setState(NO_FILTERS);
              setApplied({});
            }}
          >
            {t('clearFilters')}
          </button>
          <WithHelp id="data.dashboardFilters">
            <span className="sr-only">{t('filtersTitle')}</span>
          </WithHelp>
        </form>
      ) : null}

      {showEditor ? (
        <div className="card space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="text-sm">
              <HelpLabel htmlFor="dash-title" help="data.dashboardName">
                {t('titleLabel')}
              </HelpLabel>
              <input id="dash-title" className={INPUT} maxLength={120} value={spec.title} onChange={(e) => change({ title: e.target.value })} />
            </div>
            <div className="text-sm">
              <HelpLabel htmlFor="dash-desc" help="data.dashboardDescription">
                {t('descriptionLabel')}
              </HelpLabel>
              <input id="dash-desc" className={INPUT} maxLength={300} value={spec.description ?? ''} onChange={(e) => change({ description: e.target.value || null })} />
            </div>
          </div>
          <div className="space-y-2">
            <h2 className="text-sm font-medium">
              <WithHelp id="data.dashboardFilterDefs">{t('filterDefs')}</WithHelp>
            </h2>
            {spec.filters.map((f, i) => (
              <div key={f.id} className="flex flex-wrap items-end gap-2">
                <div className="text-sm">
                  <HelpLabel htmlFor={`fd-label-${f.id}`} help="data.dashboardFilterLabel">
                    {t('filterLabel')}
                  </HelpLabel>
                  <input
                    id={`fd-label-${f.id}`}
                    className="input w-48"
                    maxLength={60}
                    value={f.label}
                    onChange={(e) => setFilters(spec.filters.map((x, k) => (k === i ? { ...x, label: e.target.value } : x)))}
                  />
                </div>
                <div className="text-sm">
                  <HelpLabel htmlFor={`fd-col-${f.id}`} help="data.dashboardFilterColumn">
                    {t('filterColumn')}
                  </HelpLabel>
                  <input
                    id={`fd-col-${f.id}`}
                    className="input w-48"
                    value={f.column ?? ''}
                    placeholder={f.type === 'date_range' ? t('filterColumnAuto') : ''}
                    onChange={(e) =>
                      setFilters(spec.filters.map((x, k) => (k === i ? { ...x, column: e.target.value || undefined } : x)))
                    }
                  />
                </div>
                <button type="button" className="btn-secondary" aria-label={`${t('filterRemove')}: ${f.label}`} onClick={() => setFilters(spec.filters.filter((_, k) => k !== i))}>
                  <Trash2 className="h-4 w-4" aria-hidden />
                </button>
              </div>
            ))}
            <div className="flex flex-wrap gap-2">
              {!spec.filters.some((f) => f.type === 'date_range') ? (
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setFilters([...spec.filters, { id: slugId('period', spec.filters.map((f) => f.id)), type: 'date_range', label: t('filterDate') }])}
                >
                  {t('addDateFilter')}
                </button>
              ) : null}
              <button
                type="button"
                className="btn-secondary"
                onClick={() =>
                  setFilters([...spec.filters, { id: slugId('category', spec.filters.map((f) => f.id)), type: 'categorical', label: '', column: '' }])
                }
              >
                {t('addCategoryFilter')}
              </button>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" className="btn-primary" disabled={!dirty || save.isPending || !spec.title.trim()} onClick={() => save.mutate()}>
              {save.isPending ? t('saving') : t('save')}
            </button>
            {dirty ? <span className="text-sm text-ink-500">{t('unsaved')}</span> : null}
            {notice ? <span role="status" className="text-sm text-success-700 dark:text-success-400">{notice}</span> : null}
            {save.isError ? (
              <span role="alert" className="text-sm text-danger-700 dark:text-danger-400">
                {errorMessage(save.error)}
              </span>
            ) : null}
          </div>
        </div>
      ) : null}

      {render.isError ? <RetryErrorCard error={render.error} onRetry={() => void render.refetch()} /> : null}

      {spec.panels.length === 0 ? (
        <p className="text-sm text-ink-500">{t('noPanels')}</p>
      ) : (
        <div className="grid grid-cols-12 gap-4">
          {spec.panels.map((p, i) => {
            const result =
              renderedById.get(p.id) ??
              (p.kind === 'text'
                ? { id: p.id, kind: p.kind, title: p.title, width: p.width, height: p.height, text: p.text, error: null }
                : null);
            return (
              <div key={p.id} className="col-span-12 min-w-0 md:[grid-column:span_var(--w)_/_span_var(--w)]" style={{ ['--w' as string]: p.width }}>
                {result ? <PanelView panel={result} locale={i18n.language} /> : <div className="card text-sm text-ink-500">{p.title || p.id}</div>}
                {showEditor ? (
                  <div className="mt-1 flex justify-end gap-1">
                    <button type="button" className="btn-secondary" aria-label={`${t('moveUp')}: ${p.title || p.id}`} disabled={i === 0} onClick={() => change({ panels: movePanel(spec.panels, i, -1) })}>
                      <ArrowUp className="h-4 w-4" aria-hidden />
                    </button>
                    <button type="button" className="btn-secondary" aria-label={`${t('moveDown')}: ${p.title || p.id}`} disabled={i === spec.panels.length - 1} onClick={() => change({ panels: movePanel(spec.panels, i, 1) })}>
                      <ArrowDown className="h-4 w-4" aria-hidden />
                    </button>
                    <button type="button" className="btn-secondary" onClick={() => setPanelEdit({ panel: p })}>
                      {t('editPanel')}
                    </button>
                    <button type="button" className="btn-secondary" aria-label={`${t('removePanel')}: ${p.title || p.id}`} onClick={() => change({ panels: spec.panels.filter((x) => x.id !== p.id) })}>
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </button>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}

      {showEditor ? (
        spec.panels.length >= MAX_PANELS ? (
          <p className="text-sm text-ink-500">{t('panelLimit', { max: MAX_PANELS })}</p>
        ) : (
          <button type="button" className="btn-secondary inline-flex items-center gap-1.5" onClick={() => setPanelEdit({ panel: null })}>
            <Plus className="h-4 w-4" aria-hidden />
            {t('addPanel')}
          </button>
        )
      ) : null}

      {panelEdit ? (
        <PanelDialog
          open
          workspaceId={wsId}
          initial={panelEdit.panel}
          takenIds={spec.panels.filter((p) => p.id !== panelEdit.panel?.id).map((p) => p.id)}
          onSave={addPanel}
          onClose={() => setPanelEdit(null)}
        />
      ) : null}
      <VersionsDialog
        open={versionsOpen}
        dashboardId={dashboardId}
        canWrite={writable}
        onRestored={() => {
          void qc.invalidateQueries({ queryKey: ['dashboard', dashboardId] });
          void qc.invalidateQueries({ queryKey: ['dashboards', wsId] });
          setVersionsOpen(false);
        }}
        onClose={() => setVersionsOpen(false)}
      />
      <ShareDialog open={shareOpen} dashboardId={dashboardId} filters={applied} onClose={() => setShareOpen(false)} />
    </div>
  );
}
