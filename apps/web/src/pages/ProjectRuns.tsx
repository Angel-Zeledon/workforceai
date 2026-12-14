/**
 * /workspaces/:wsId/projects/:projectId/runs — every training run across the
 * project, newest first. Server-paginated (`GET /projects/{id}/runs`).
 */

import { useEffect, useState } from 'react';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { Cpu, GitCompare, Play, Table2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { runsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { useProjectAccess } from '@/hooks/useProjectAccess';
import type { ProjectRunItem } from '@/api/types';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { useRunLabels } from '@/components/runLabels';
import { PageHeader } from '@/components/ui/PageHeader';
import { Pagination } from '@/components/ui/Pagination';
import { DEFAULT_PAGE_SIZE } from '@/components/ui/paginate';
import { EMPTY_VALUE, formatDateTime, formatDecimal } from '@/i18n/format';
import { displayExperimentName } from '@/nav/routes';
import { openInPipelineHref } from '@/nav/runLinks';
import { WithHelp } from '@/components/ui/HelpTip';
import { useUrlState } from '@/nav/useUrlState';
import { useIsDesktop } from '@/hooks/useMediaQuery';

const STATUSES = ['queued', 'running', 'succeeded', 'failed', 'cancelled'] as const;
const COLUMNS = ['run', 'status', 'bestModel', 'metric'] as const;
/** Wait this long after the last keystroke before asking the server. */
const SEARCH_DEBOUNCE_MS = 300;

export function ProjectRuns() {
  const { t } = useTranslation('runs');
  const desktop = useIsDesktop();
  const { t: tt } = useTranslation('tracking');
  const { t: tj } = useTranslation('training');
  const { wsId = '', projectId = '' } = useParams<{ wsId: string; projectId: string }>();
  // Filters and page live in the URL: leaving the list and coming back keeps them.
  const { params, patch, page, setPage } = useUrlState();
  const statusParam = params.get('status') ?? '';
  const status = (STATUSES as readonly string[]).includes(statusParam) ? statusParam : '';
  const q = params.get('q') ?? '';
  const [search, setSearch] = useState(q);
  const base = `/workspaces/${wsId}/projects/${projectId}`;

  const { canEdit } = useProjectAccess(projectId);

  // The search runs on the server so it covers every page, not only the one
  // on screen; debounced so typing does not fire a request per keystroke.
  useEffect(() => {
    const id = setTimeout(() => {
      const next = search.trim();
      if (next !== q) patch({ q: next, page: null });
    }, SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(id);
    // Only typing asks; `q` moving on its own (Back) must not be undone.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  const list = useQuery({
    queryKey: ['project-runs', projectId, status, q, page],
    queryFn: () =>
      runsApi.listForProject(projectId, {
        limit: DEFAULT_PAGE_SIZE,
        offset: page * DEFAULT_PAGE_SIZE,
        status: status || undefined,
        q: q || undefined,
      }),
    enabled: !!projectId,
    placeholderData: keepPreviousData,
  });

  const items = list.data?.items ?? [];
  // Runs logged from code can be picked (2 to 6) and compared side by side.
  const [picked, setPicked] = useState<string[]>([]);
  const hasCode = items.some((r) => r.source === 'code');
  const toggle = (id: string) =>
    setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : p.length >= 6 ? p : [...p, id]));
  const pristine = !status && !q;
  const train = canEdit ? { label: t('projectRuns.train'), icon: Play, to: `${base}/pipeline-studio` } : undefined;

  return (
    <div className="space-y-6">
      <PageHeader
        title={<WithHelp id="terms.run">{t('projectRuns.title')}</WithHelp>}
        meta={t('projectRuns.subtitle')}
        primary={train}
        secondary={[
          ...(hasCode
            ? [
                { label: tt('runs.openTracking'), icon: Table2, to: `${base}/tracking` },
                {
                  label: t('tracking.runsList.compare', { count: picked.length }),
                  icon: GitCompare,
                  to: `${base}/tracking/compare?runs=${picked.join(',')}`,
                  disabled: picked.length < 2,
                  title: picked.length < 2 ? t('tracking.runsList.compareHint') : undefined,
                },
              ]
            : []),
          // Training jobs: your own code on your machines (their runs are listed here too).
          { label: tj('jobs.fromCode'), icon: Cpu, to: `${base}/training-jobs` },
        ]}
      />

      <div className="flex flex-wrap items-end gap-3">
        <label className="field">
          <span className="muted small">{t('projectRuns.filters.status')}</span>
          <select
            className="input"
            value={status}
            onChange={(e) => patch({ status: e.target.value, page: null })}
          >
            <option value="">{t('projectRuns.filters.allStatuses')}</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`runStatus.${s}`)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span className="muted small">{t('projectRuns.filters.search')}</span>
          <input
            className="input"
            type="search"
            value={search}
            placeholder={t('projectRuns.filters.searchPlaceholder')}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
      </div>

      {list.isLoading && (
        <div className="card text-sm text-ink-500">{t('projectRuns.loading')}</div>
      )}
      {list.isError && (
        <div role="alert" className="card flex flex-wrap items-center justify-between gap-3 text-sm text-danger-600 dark:text-danger-400">
          <span>
            {t('projectRuns.error')} {errorMessage(list.error)}
          </span>
          <Button onClick={() => void list.refetch()}>{t('actions.retry', { ns: 'common' })}</Button>
        </div>
      )}
      {list.data && items.length === 0 && pristine && (
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-10 text-center">
          <h2 className="text-base font-semibold">{t('projectRuns.emptyTitle')}</h2>
          <p className="mt-1 text-sm text-ink-500">{t('projectRuns.emptyBody')}</p>
          {canEdit && (
            <Link className="btn-primary mt-5 inline-flex" to={`${base}/pipeline-studio`}>
              {t('projectRuns.emptyCta')}
            </Link>
          )}
        </div>
      )}
      {list.data && items.length === 0 && !pristine && (
        <p className="text-sm text-ink-500">{t('projectRuns.noMatch')}</p>
      )}
      {items.length > 0 && !desktop && (
        <ul className="space-y-2.5" aria-label={t('projectRuns.columns.run')}>
          {items.map((r) => (
            <RunCard
              key={r.id}
              run={r}
              selectable={hasCode}
              checked={picked.includes(r.id)}
              onToggle={() => toggle(r.id)}
              pipelineHref={openInPipelineHref({ ...r, workspace_id: wsId, project_id: projectId })}
            />
          ))}
        </ul>
      )}
      {items.length > 0 && desktop && (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900 border-b border-ink-200 dark:border-ink-800">
                <tr>
                  {hasCode && <th className="w-8 px-3 py-2" aria-label={t('tracking.runsList.compareHint')} />}
                  {COLUMNS.map((c) => (
                    <th key={c} className="px-4 py-2 text-left font-medium">
                      {c === 'run' || c === 'bestModel' ? (
                        <WithHelp id={c === 'run' ? 'runs.runColumns' : 'runs.bestModel'}>
                          {t(`projectRuns.columns.${c}`)}
                        </WithHelp>
                      ) : (
                        t(`projectRuns.columns.${c}`)
                      )}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.map((r) => (
                  <RunRow
                    key={r.id}
                    run={r}
                    selectable={hasCode}
                    checked={picked.includes(r.id)}
                    onToggle={() => toggle(r.id)}
                    pipelineHref={openInPipelineHref({ ...r, workspace_id: wsId, project_id: projectId })}
                  />
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <Pagination page={page} total={list.data?.total ?? 0} onPage={setPage} />
    </div>
  );
}

export function RunRow({
  run,
  pipelineHref,
  projectHref,
  selectable = false,
  checked = false,
  onToggle,
}: {
  run: ProjectRunItem;
  pipelineHref: string | null;
  /** Workspace-wide list: link of the project column (the column is hidden when unset). */
  projectHref?: string;
  /** Runs from code can be picked for the compare page. */
  selectable?: boolean;
  checked?: boolean;
  onToggle?: () => void;
}) {
  const { t } = useTranslation('runs');
  const { bestName: bestLabel, metricName } = useRunLabels();
  const bestName = bestLabel(run.best_model_id, run.best_model_name);
  const fromCode = run.source === 'code';
  const title =
    run.tracking_name ||
    run.pipeline_name ||
    (run.experiment_name ? displayExperimentName(run.experiment_name) : run.id.slice(0, 8));
  return (
    <tr className="border-b border-ink-100 last:border-0 dark:border-ink-800">
      {selectable && (
        <td className="px-3 py-2">
          {fromCode && (
            <input
              type="checkbox"
              checked={checked}
              onChange={() => onToggle?.()}
              aria-label={t('tracking.runsList.select', { name: title })}
            />
          )}
        </td>
      )}
      <td className="px-4 py-2">
        <Link
          to={pipelineHref ?? `/runs/${run.id}`}
          title={t('projectRuns.runId', { id: run.id })}
          className="font-medium text-accent-600 hover:underline dark:text-accent-400"
        >
          {title}
        </Link>
        {fromCode && <span className="pill-accent ml-2 align-middle">{t('tracking.fromCode')}</span>}
        <div className="flex flex-wrap gap-x-3 text-xs text-ink-500 dark:text-ink-400">
          <span>{formatDateTime(run.started_at ?? run.created_at)}</span>
          {run.pipeline_spec_version != null && (
            <span data-testid="run-version">{t('projectRuns.version', { version: run.pipeline_spec_version })}</span>
          )}
          {pipelineHref && (
            <Link to={pipelineHref} className="text-accent-600 hover:underline dark:text-accent-400">
              {t('runPage.openInPipeline')}
            </Link>
          )}
        </div>
      </td>
      {projectHref && (
        <td className="px-4 py-2">
          <Link to={projectHref} className="text-accent-600 hover:underline dark:text-accent-400">
            {run.project_name ?? run.project_id}
          </Link>
        </td>
      )}
      <td className="px-4 py-2">
        <RunStatusPill status={run.status} />
      </td>
      <td className="px-4 py-2">
        {fromCode ? (
          EMPTY_VALUE
        ) : bestName ? (
          <>
            {bestName}
          </>
        ) : (
          EMPTY_VALUE
        )}
      </td>
      <td className="px-4 py-2 tabular-nums">
        {run.primary_metric && run.primary_metric_value != null
          ? `${metricName(run.primary_metric)} ${formatDecimal(run.primary_metric_value, 4)}`
          : EMPTY_VALUE}
      </td>
    </tr>
  );
}

/**
 * Phone layout of a run (below `md`): one card with the title, status,
 * best model and metric. Same data as `RunRow`; the whole card is the tap
 * target of the run link and every control is at least 44px tall.
 */
export function RunCard({
  run,
  pipelineHref,
  projectHref,
  selectable = false,
  checked = false,
  onToggle,
}: {
  run: ProjectRunItem;
  pipelineHref: string | null;
  projectHref?: string;
  selectable?: boolean;
  checked?: boolean;
  onToggle?: () => void;
}) {
  const { t } = useTranslation('runs');
  const { bestName: bestLabel, metricName } = useRunLabels();
  const bestName = bestLabel(run.best_model_id, run.best_model_name);
  const fromCode = run.source === 'code';
  const title =
    run.tracking_name ||
    run.pipeline_name ||
    (run.experiment_name ? displayExperimentName(run.experiment_name) : run.id.slice(0, 8));
  return (
    <li className="card p-3.5" data-testid="run-card">
      <div className="flex items-start justify-between gap-3">
        <Link
          to={pipelineHref ?? `/runs/${run.id}`}
          className="flex min-h-[44px] min-w-0 flex-1 flex-col justify-center font-medium text-accent-600 dark:text-accent-400"
        >
          <span className="break-words">{title}</span>
          <span className="text-xs font-normal text-ink-500 dark:text-ink-400">
            {formatDateTime(run.started_at ?? run.created_at)}
            {run.pipeline_spec_version != null && ` · ${t('projectRuns.version', { version: run.pipeline_spec_version })}`}
          </span>
        </Link>
        <div className="flex shrink-0 items-center gap-2 pt-1.5">
          <RunStatusPill status={run.status} />
          {selectable && fromCode && (
            <input
              type="checkbox"
              checked={checked}
              onChange={() => onToggle?.()}
              aria-label={t('tracking.runsList.select', { name: title })}
              className="h-5 w-5"
            />
          )}
        </div>
      </div>
      <dl className="mt-1.5 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-[13px]">
        {projectHref && (
          <>
            <dt className="text-ink-500 dark:text-ink-400">{t('workspaceRuns.project')}</dt>
            <dd className="text-right">
              <Link to={projectHref} className="text-accent-600 dark:text-accent-400">
                {run.project_name ?? run.project_id}
              </Link>
            </dd>
          </>
        )}
        <dt className="text-ink-500 dark:text-ink-400">{t('projectRuns.columns.bestModel')}</dt>
        <dd className="break-words text-right">{fromCode ? EMPTY_VALUE : bestName || EMPTY_VALUE}</dd>
        <dt className="text-ink-500 dark:text-ink-400">{t('projectRuns.columns.metric')}</dt>
        <dd className="text-right tabular-nums">
          {run.primary_metric && run.primary_metric_value != null
            ? `${metricName(run.primary_metric)} ${formatDecimal(run.primary_metric_value, 4)}`
            : EMPTY_VALUE}
        </dd>
      </dl>
    </li>
  );
}
