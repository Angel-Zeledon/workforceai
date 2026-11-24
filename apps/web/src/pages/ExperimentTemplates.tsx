/**
 * /workspaces/:wsId/templates — saved experiment configs.
 *
 * Each row is a (task, setup_params, plan_params) bundle that the
 * NewExperiment screen can pre-populate from. Admin-only writes; viewers
 * can read.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { templatesApi, type ExperimentTemplate } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Pagination } from '@/components/ui/Pagination';
import { clampPage, paginate } from '@/components/ui/paginate';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { ConfirmDeleteDialog } from '@/components/automation/ConfirmDeleteDialog';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { WithHelp } from '@/components/ui/HelpTip';

const TASKS = ['classification', 'regression', 'clustering', 'anomaly', 'time_series'];

const TASK_KEY = {
  classification: 'experimentTemplates.tasks.classification',
  regression: 'experimentTemplates.tasks.regression',
  clustering: 'experimentTemplates.tasks.clustering',
  anomaly: 'experimentTemplates.tasks.anomaly',
  time_series: 'experimentTemplates.tasks.time_series',
} as const;

/** Task label; tasks the UI does not know show as sent by the API. */
function taskLabel(t: TFunction<'automation'>, task: string): string {
  const key = TASK_KEY[task as keyof typeof TASK_KEY];
  return key ? t(key) : task;
}

export function ExperimentTemplates() {
  const { wsId } = useParams<{ wsId: string }>();
  const workspaceId = wsId ?? '';
  const qc = useQueryClient();
  const { t } = useTranslation('automation');

  const list = useQuery({
    queryKey: ['workspaces', workspaceId, 'templates'],
    queryFn: () => templatesApi.list(workspaceId),
    enabled: !!workspaceId,
  });

  // Writes are admin-only on the API; stay optimistic while the role loads.
  const access = useWorkspaceAccess(workspaceId);
  const canManage = access.isLoading || access.isAdmin;
  const [deleting, setDeleting] = useState<ExperimentTemplate | null>(null);

  const remove = useMutation({
    mutationFn: (tpl: ExperimentTemplate) => templatesApi.remove(tpl.id),
    onSuccess: () => {
      setDeleting(null);
      return qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'templates'] });
    },
  });

  const [page, setPage] = useState(0);

  return (
    <div className="space-y-6">
      <SectionHeader title={t('experimentTemplates.title')} description={t('experimentTemplates.subtitle')} />

      <div className="grid grid-cols-1 items-start gap-6 2xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        {canManage ? (
          <NewTemplateForm workspaceId={workspaceId} />
        ) : (
          <section className="card text-sm text-ink-600 dark:text-ink-300">
            {t('experimentTemplates.adminOnly')}
          </section>
        )}

      <section>
        <h2 className="h-section mb-4">{t('experimentTemplates.savedTitle')}</h2>
        {list.isPending ? (
          <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
        ) : list.error ? (
          <div className="card flex flex-wrap items-center gap-3 text-sm text-danger-700 dark:text-danger-400">
            <span>{errorMessage(list.error)}</span>
            <button type="button" className="btn-secondary" onClick={() => list.refetch()}>
              {t('actions.retry', { ns: 'common' })}
            </button>
          </div>
        ) : !list.data || list.data.items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center text-sm text-ink-500">
            <Trans
              t={t}
              i18nKey="experimentTemplates.empty"
              components={{ code: <code className="font-mono mx-1" /> }}
            />
          </div>
        ) : (
          <div className="card overflow-hidden p-0">
            <div className="overflow-x-auto table-scroll">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('experimentTemplates.columns.name')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('experimentTemplates.columns.task')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('experimentTemplates.columns.description')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('experimentTemplates.columns.setupKeys')}</th>
                  {canManage ? (
                    <th className="px-4 py-2 text-right font-medium">{t('experimentTemplates.columns.action')}</th>
                  ) : null}
                </tr>
              </thead>
              <tbody>
                {paginate(list.data.items, clampPage(page, list.data.items.length)).map((tpl: ExperimentTemplate) => (
                  <tr
                    key={tpl.id}
                    className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                  >
                    <td className="px-4 py-2 font-medium text-ink-900 dark:text-ink-50">
                      {tpl.name}
                    </td>
                    <td className="px-4 py-2">
                      <span className="pill-neutral">{taskLabel(t, tpl.task)}</span>
                    </td>
                    <td className="px-4 py-2 text-ink-700 dark:text-ink-300 max-w-xs truncate">
                      {tpl.description ?? <span className="text-ink-500 dark:text-ink-400">—</span>}
                    </td>
                    <td className="px-4 py-2 text-xs font-mono text-ink-500">
                      {Object.keys(tpl.setup_params).join(', ') || t('experimentTemplates.emptyParams')}
                    </td>
                    {canManage ? (
                      <td className="px-4 py-2 text-right text-xs">
                        <button
                          type="button"
                          className="text-danger-700 dark:text-danger-400 hover:underline"
                          aria-label={t('experimentTemplates.deleteAria', { name: tpl.name })}
                          onClick={() => {
                            remove.reset();
                            setDeleting(tpl);
                          }}
                        >
                          {t('actions.delete', { ns: 'common' })}
                        </button>
                      </td>
                    ) : null}
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}
        <Pagination
          page={clampPage(page, list.data?.items.length ?? 0)}
          total={list.data?.items.length ?? 0}
          onPage={setPage}
          className="mt-3"
        />
      </section>
      </div>

      <ConfirmDeleteDialog
        open={deleting !== null}
        title={t('experimentTemplates.deleteTitle')}
        body={deleting ? t('experimentTemplates.deleteConfirm', { name: deleting.name }) : null}
        confirmLabel={t('actions.delete', { ns: 'common' })}
        pendingLabel={t('experimentTemplates.deleting')}
        pending={remove.isPending}
        error={remove.error}
        onConfirm={() => deleting && remove.mutate(deleting)}
        onClose={() => setDeleting(null)}
      />
    </div>
  );
}

/** Parses the setup-params box: a JSON object, or `null` when it is not one. */
// eslint-disable-next-line react-refresh/only-export-components
export function parseSetupParams(text: string): Record<string, unknown> | null {
  try {
    const v: unknown = JSON.parse(text);
    return v !== null && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function NewTemplateForm({ workspaceId }: { workspaceId: string }) {
  const qc = useQueryClient();
  const { t } = useTranslation('automation');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [task, setTask] = useState(TASKS[0]);
  const [setupParamsText, setSetupParamsText] = useState(
    '{\n  "session_id": 42,\n  "fold": 5,\n  "verbose": false\n}',
  );

  const create = useMutation({
    mutationFn: () =>
      templatesApi.create(workspaceId, {
        name: name.trim(),
        description,
        task,
        setup_params: parseSetupParams(setupParamsText) ?? {},
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'templates'] });
      setName('');
      setDescription('');
    },
  });

  // Never show the browser's SyntaxError text: it is English and says nothing useful.
  const parseError = parseSetupParams(setupParamsText) === null;

  return (
    <section className="card">
      <h2 className="text-sm font-medium text-ink-900 dark:text-ink-50 mb-3">{t('experimentTemplates.newTitle')}</h2>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div>
          <label className="field" htmlFor="t-name">{t('experimentTemplates.nameLabel')}</label>
          <input
            id="t-name"
            className="input"
            maxLength={128}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('experimentTemplates.namePlaceholder')}
          />
        </div>
        <div>
          <WithHelp id="studio.task">
            <label className="field" htmlFor="t-task">{t('experimentTemplates.taskLabel')}</label>
          </WithHelp>
          <select
            id="t-task"
            className="input"
            value={task}
            onChange={(e) => setTask(e.target.value)}
          >
            {TASKS.map((task) => (
              <option key={task} value={task}>{taskLabel(t, task)}</option>
            ))}
          </select>
        </div>
        <div className="md:col-span-2">
          <label className="field" htmlFor="t-desc">{t('experimentTemplates.descriptionLabel')}</label>
          <input
            id="t-desc"
            className="input"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <div className="md:col-span-2">
          <WithHelp id="studio.setupParams">
            <label className="field" htmlFor="t-setup">{t('experimentTemplates.setupParamsLabel')}</label>
          </WithHelp>
          <textarea
            id="t-setup"
            className="input font-mono text-xs"
            rows={6}
            value={setupParamsText}
            onChange={(e) => setSetupParamsText(e.target.value)}
          />
          {parseError && (
            <p className="error mt-1">{t('experimentTemplates.jsonInvalid')}</p>
          )}
        </div>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <button
          className="btn-primary"
          disabled={!name.trim() || parseError || create.isPending}
          onClick={() => create.mutate()}
        >
          {create.isPending ? t('experimentTemplates.submitting') : t('experimentTemplates.submit')}
        </button>
        {create.error && (
          <p className="error">{errorMessage(create.error)}</p>
        )}
      </div>
    </section>
  );
}
