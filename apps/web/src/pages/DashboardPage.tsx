/**
 * /workspaces/:wsId/dashboards/:dashboardId: view a dashboard with its global filters; writers edit the
 * document (panels, filters), save it as a new version, restore older versions and create read-only links.
 */
import { AccessButton } from '@/components/access/AccessPanel';
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowDown, ArrowUp, MessageSquare, Pencil, Plus, Trash2, X } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsApi } from '@/api/endpoints';
import { dashboardsDepthApi } from '@/api/dashboardsDepth';
import type { DashboardFilterDef, DashboardPanelSpec, DashboardSpec, PanelClick, PanelResult, RenderFilters } from '@/api/dashboardTypes';
import { DashboardComments, type CommentFocus } from '@/components/dashboards/DashboardComments';
import { CalcEditor, ThemePicker } from '@/components/dashboards/DashboardSettings';
import { DrillRowsDialog, type DrillTarget } from '@/components/dashboards/DrillRowsDialog';
import { ExportMenu } from '@/components/dashboards/ExportMenu';
import { PanelDialog } from '@/components/dashboards/PanelDialog';
import { PanelView, type PanelActions, type PanelNote } from '@/components/dashboards/PanelView';
import { SaveTemplateDialog } from '@/components/dashboards/SaveTemplateDialog';
import { ShareDialog } from '@/components/dashboards/ShareDialog';
import { VersionsDialog } from '@/components/dashboards/VersionsDialog';
import { buildFilters, MAX_PANELS, movePanel, slugId } from '@/components/dashboards/dashboards.helpers';
import {
  anchorOf,
  commentCounts,
  crossChips,
  dashboardCommentsKey,
  dashboardDrillLink,
  exploreLink,
  parseAnchor,
  parseCrossParam,
  phoneLayout,
  removeCross,
  toggleCross,
  type CrossMap,
} from '@/components/dashboards/depth.helpers';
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
  const { t: t2 } = useTranslation('dashboardsDepth');
  const { wsId = '', dashboardId = '' } = useParams<{ wsId: string; dashboardId: string }>();
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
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
  const crossParam = search.get('cross');
  const [cross, setCross] = useState<CrossMap>(() => parseCrossParam(crossParam));
  const [rowsTarget, setRowsTarget] = useState<DrillTarget | null>(null);
  const [commentFocus, setCommentFocus] = useState<CommentFocus | null>(null);
  const [templateOpen, setTemplateOpen] = useState(false);
  const [phone, setPhone] = useState(false);
  const [showHidden, setShowHidden] = useState(false);

  const detail = useQuery({ queryKey: ['dashboard', dashboardId], queryFn: () => dashboardsApi.get(dashboardId), enabled: !!dashboardId });
  const version = detail.data?.current_version;
  // What the render asks for: the filter form plus the marks picked in other panels.
  const effective = useMemo<RenderFilters>(() => (Object.keys(cross).length ? { ...applied, cross } : applied), [applied, cross]);
  const render = useQuery({
    queryKey: ['dashboard-render', dashboardId, version, effective],
    queryFn: () => dashboardsApi.render(dashboardId, effective),
    enabled: !!dashboardId && version !== undefined,
  });
  const dashSchema = useQuery({ queryKey: ['dashboard-schema'], queryFn: () => dashboardsDepthApi.schema(), staleTime: 3_600_000, retry: false });
  const commentsQ = useQuery({
    queryKey: dashboardCommentsKey(dashboardId),
    queryFn: () => dashboardsDepthApi.comments.list(dashboardId),
    enabled: !!dashboardId,
    retry: false,
  });
  const others = useQuery({
    queryKey: ['dashboards', wsId],
    queryFn: () => dashboardsApi.list(wsId),
    enabled: !!wsId && editing && canWrite,
  });

  // A drill from another dashboard arrives as `?cross=`.
  useEffect(() => {
    setCross(parseCrossParam(crossParam));
  }, [crossParam, dashboardId]);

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
  const commentList = useMemo(() => commentsQ.data?.items ?? [], [commentsQ.data]);
  const counts = useMemo(() => commentCounts(commentList), [commentList]);
  const notesByPanel = useMemo(() => {
    const out: Record<string, PanelNote[]> = {};
    for (const c of commentList) {
      const a = parseAnchor(c.anchor);
      if (a?.x) (out[a.panel] ??= []).push({ id: c.id, x: a.x, body: c.body });
    }
    return out;
  }, [commentList]);
  const layout = useMemo(() => phoneLayout(spec?.panels ?? []), [spec?.panels]);
  const rank = useMemo(() => new Map([...layout.visible, ...layout.hidden].map((p, i) => [p.id, i])), [layout]);
  const hiddenIds = useMemo(() => new Set(layout.hidden.map((p) => p.id)), [layout]);
  const panelTitles = useMemo(() => Object.fromEntries((spec?.panels ?? []).map((p) => [p.id, p.title || p.id])), [spec?.panels]);
  const theme = showEditor ? spec?.theme : (render.data?.theme ?? spec?.theme);

  if (detail.isLoading) return <p className="text-sm text-ink-500">{tc('states.loading')}</p>;
  if (detail.isError || !detail.data || !spec) {
    return <RetryErrorCard error={detail.error} onRetry={() => void detail.refetch()} />;
  }

  const lang = i18n.language;
  const clearCross = () => {
    setCross({});
    if (search.has('cross')) {
      const next = new URLSearchParams(search);
      next.delete('cross');
      setSearch(next, { replace: true });
    }
  };
  const panelActions: PanelActions = {
    onCross: (panel: PanelResult, click: PanelClick, value: string) => setCross((c) => toggleCross(c, click.column, value, panel.id)),
    onDrill: (panel: PanelResult, click: PanelClick, value: string) => {
      const to = click.drill?.to ?? 'rows';
      const source = spec.panels.find((p) => p.id === panel.id);
      if (to === 'dashboard' && click.drill?.dashboard_id) {
        navigate(dashboardDrillLink(wsId, click.drill.dashboard_id, click.column, value));
      } else if (to === 'explore') {
        navigate(exploreLink(wsId, source?.data_source_id, click.column, value));
      } else {
        setRowsTarget({ panelId: panel.id, title: panel.title, column: click.column, value });
      }
    },
    onNote: writable ? (panelId, x) => setCommentFocus({ anchor: anchorOf(panelId, x), panel: panelId }) : undefined,
    onComments: (panelId) => setCommentFocus({ anchor: anchorOf(panelId), panel: panelId }),
  };
  const addPanel = (panel: DashboardPanelSpec) => {
    const exists = spec.panels.some((p) => p.id === panel.id);
    change({ panels: exists ? spec.panels.map((p) => (p.id === panel.id ? panel : p)) : [...spec.panels, panel] });
    setPanelEdit(null);
  };

  return (
    <div className={commentFocus ? 'grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]' : undefined}>
    <div className="min-w-0 space-y-5">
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
            <ExportMenu dashboardId={dashboardId} filters={effective} version={detail.data.current_version} />
            <button
              type="button"
              className="btn-secondary inline-flex items-center gap-1.5"
              aria-pressed={commentFocus !== null}
              onClick={() => setCommentFocus((f) => (f ? null : { anchor: null, panel: null }))}
            >
              <MessageSquare className="h-4 w-4" aria-hidden />
              {t2('comments.button', { count: commentList.length })}
            </button>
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
          <ThemePicker theme={spec.theme} schema={dashSchema.data} locale={lang} onChange={(theme) => change({ theme })} />
          <CalcEditor calcs={spec.calculations ?? []} max={dashSchema.data?.limits.calculations ?? 10} onChange={(calculations) => change({ calculations: calculations.length ? calculations : undefined })} />
          <div className="flex flex-wrap items-center gap-4">
            <span className="inline-flex items-center gap-1.5 text-sm">
              <label className="inline-flex items-center gap-1.5">
                <input type="checkbox" checked={phone} onChange={(e) => setPhone(e.target.checked)} />
                {t2('phone.preview')}
              </label>
              <HelpTip id="bidash.phonePreview" />
            </span>
            <span className="inline-flex items-center gap-1.5">
              <button type="button" className="btn-secondary" disabled={dirty || spec.panels.length === 0} onClick={() => setTemplateOpen(true)}>
                {t2('saveTemplate.button')}
              </button>
              <HelpTip id="bidash.saveTemplate" />
              {dirty ? <span className="text-xs text-ink-500">{t2('saveTemplate.saveFirst')}</span> : null}
            </span>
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

      {Object.keys(cross).length > 0 ? (
        <div role="group" aria-label={t2('cross.title')} className="flex flex-wrap items-center gap-2 text-sm">
          <span className="inline-flex items-center gap-1 text-ink-500">
            {t2('cross.title')}
            <HelpTip id="bidash.crossFilter" />
          </span>
          {crossChips(cross).map((c) => (
            <span key={c.column} className="inline-flex items-center gap-1 rounded-full bg-accent-50 px-2.5 py-1 text-xs text-accent-800 dark:bg-accent-500/15 dark:text-accent-300">
              <span>{`${c.column}: ${c.values.join(', ')}`}</span>
              <button type="button" aria-label={t2('cross.remove', { column: c.column })} className="rounded-full p-0.5 hover:bg-accent-100 dark:hover:bg-accent-500/25" onClick={() => setCross((m) => removeCross(m, c.column))}>
                <X className="h-3 w-3" aria-hidden />
              </button>
            </span>
          ))}
          <button type="button" className="btn-secondary" onClick={clearCross}>
            {t2('cross.clearAll')}
          </button>
        </div>
      ) : null}

      {render.isError ? <RetryErrorCard error={render.error} onRetry={() => void render.refetch()} /> : null}

      {spec.panels.length === 0 ? (
        <p className="text-sm text-ink-500">{t('noPanels')}</p>
      ) : (
        <div className={phone ? 'mx-auto w-full max-w-[360px] rounded-2xl border border-dashed border-ink-300 p-2 dark:border-ink-600' : undefined} data-phone-preview={phone ? 'on' : undefined}>
          {layout.hidden.length > 0 ? (
            <div className={`mb-2 ${phone ? '' : 'md:hidden'}`}>
              <button type="button" className="btn-secondary" aria-pressed={showHidden} onClick={() => setShowHidden((v) => !v)}>
                {showHidden ? t2('phone.hideHidden') : t2('phone.showHidden', { count: layout.hidden.length })}
              </button>
            </div>
          ) : null}
          <div className={`grid min-w-0 gap-4 ${phone ? 'grid-cols-1' : 'grid-cols-12'}`}>
            {spec.panels.map((p, i) => {
              const result =
                renderedById.get(p.id) ??
                (p.kind === 'text'
                  ? { id: p.id, kind: p.kind, title: p.title, width: p.width, height: p.height, text: p.text, error: null }
                  : null);
              const hidden = hiddenIds.has(p.id) && !showHidden;
              const wide = phone ? '' : 'md:[grid-column:span_var(--w)_/_span_var(--w)]';
              const order = phone ? '[order:var(--mo)]' : 'max-md:[order:var(--mo)]';
              return (
                <div
                  key={p.id}
                  data-phone-rank={rank.get(p.id)}
                  data-phone-hidden={hiddenIds.has(p.id) ? 'true' : undefined}
                  className={`${phone ? '' : 'col-span-12'} min-w-0 ${wide} ${order} ${hidden ? (phone ? 'hidden' : 'max-md:hidden') : ''}`}
                  style={{ ['--w' as string]: p.width, ['--mo' as string]: rank.get(p.id) ?? i }}
                >
                  {result ? (
                    <PanelView
                      panel={result}
                      locale={lang}
                      theme={theme}
                      schema={dashSchema.data}
                      cross={cross}
                      actions={panelActions}
                      notes={notesByPanel[p.id]}
                      commentCount={counts[p.id] ?? 0}
                    />
                  ) : (
                    <div className="card text-sm text-ink-500">{p.title || p.id}</div>
                  )}
                  {showEditor ? (
                    <div className="mt-1 flex flex-wrap justify-end gap-1">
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
          calcs={spec.calculations ?? []}
          dashboards={(others.data?.items ?? []).filter((d) => d.id !== dashboardId).map((d) => ({ id: d.id, name: d.name }))}
          rendered={panelEdit.panel ? (renderedById.get(panelEdit.panel.id) ?? null) : null}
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
      <DrillRowsDialog dashboardId={dashboardId} target={rowsTarget} filters={effective} locale={lang} onClose={() => setRowsTarget(null)} />
      <SaveTemplateDialog open={templateOpen} workspaceId={wsId} dashboardId={dashboardId} defaultName={spec.title} onClose={() => setTemplateOpen(false)} />
    </div>
    {commentFocus ? (
      <DashboardComments
        dashboardId={dashboardId}
        comments={commentList}
        canWrite={writable}
        focus={commentFocus}
        panelTitles={panelTitles}
        onFocus={setCommentFocus}
        onClose={() => setCommentFocus(null)}
      />
    ) : null}
    </div>
  );
}
