/**
 * Model Library section: per-workspace, per-task model registry view.
 *
 * Lists every model the engine ships for a given task, with toggleable
 * ``enabled`` flags. Lazy-seeded on first read of a workspace + task pair.
 *
 * v1: enabling/disabling is informational + UI-driven; engine-side
 * enforcement (filtering ``compare_models``) lands in V2.
 */

import { useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { modelLibraryApi, type ModelLibraryRow } from '@/api/endpoints';

export interface ModelLibrarySectionProps {
  workspaceId: string;
}

const TASKS = ['classification', 'regression', 'clustering', 'anomaly', 'time_series'] as const;
type Task = (typeof TASKS)[number];

export function ModelLibrarySection({ workspaceId }: ModelLibrarySectionProps) {
  const { t } = useTranslation('models');
  const [task, setTask] = useState<Task>('classification');
  const qc = useQueryClient();

  const { data, isPending } = useQuery({
    queryKey: ['workspaces', workspaceId, 'model-library', task],
    queryFn: () => modelLibraryApi.list(workspaceId, task),
    enabled: !!workspaceId,
  });

  const patch = useMutation({
    mutationFn: (vars: { id: string; enabled: boolean }) =>
      modelLibraryApi.patch(workspaceId, vars.id, { enabled: vars.enabled }),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'model-library'] }),
  });

  const sync = useMutation({
    mutationFn: () => modelLibraryApi.sync(workspaceId, task),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['workspaces', workspaceId, 'model-library'] }),
  });

  return (
    <section>
      <div className="rounded-md border border-amber-400/60 bg-amber-50 dark:bg-amber-950/30 dark:border-amber-600/40 px-3 py-2 mb-4 text-xs text-amber-900 dark:text-amber-200">
        <Trans
          t={t}
          i18nKey="modelLibrary.notice"
          components={{ strong: <strong />, code: <code className="font-mono" /> }}
        />
      </div>

      <div className="flex items-end justify-between gap-4 mb-4">
        <div>
          <h2 className="h-section">{t('modelLibrary.title')}</h2>
          <p className="text-xs text-ink-500 mt-1">
            <Trans
              t={t}
              i18nKey="modelLibrary.subtitle"
              components={{ code: <code className="font-mono" /> }}
            />
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <select
            aria-label={t('modelLibrary.taskAria')}
            className="input py-1.5 text-sm w-auto"
            value={task}
            onChange={(e) => setTask(e.target.value as Task)}
          >
            {TASKS.map((k) => (
              <option key={k} value={k}>
                {t(`modelLibrary.tasks.${k}`)}
              </option>
            ))}
          </select>
          <button
            className="btn-secondary text-xs py-1.5 px-2.5"
            onClick={() => sync.mutate()}
            disabled={sync.isPending}
          >
            {sync.isPending ? t('modelLibrary.syncing') : t('modelLibrary.sync')}
          </button>
        </div>
      </div>

      {isPending ? (
        <div className="card text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</div>
      ) : !data || data.items.length === 0 ? (
        <div className="rounded-xl border border-dashed border-ink-300 dark:border-ink-700 p-8 text-center text-sm text-ink-500">
          {t('modelLibrary.empty', { task: t(`modelLibrary.tasks.${task}`) })}
        </div>
      ) : (
        <div className="card overflow-hidden p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-white text-ink-500 dark:bg-ink-900">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">{t('modelLibrary.modelId')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('fields.name', { ns: 'common' })}</th>
                  <th className="px-4 py-2 text-center font-medium">{t('modelLibrary.enabled')}</th>
                  <th className="px-4 py-2 text-left font-medium">{t('modelLibrary.customParams')}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((row: ModelLibraryRow) => (
                  <tr
                    key={row.id}
                    className="border-t border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-950/40"
                  >
                    <td className="px-4 py-2 font-mono text-ink-900 dark:text-ink-50">
                      {row.model_id}
                    </td>
                    <td className="px-4 py-2 text-ink-700 dark:text-ink-300">
                      {row.name}
                    </td>
                    <td className="px-4 py-2 text-center">
                      <input
                        type="checkbox"
                        checked={row.enabled}
                        disabled={patch.isPending}
                        onChange={(e) =>
                          patch.mutate({ id: row.id, enabled: e.target.checked })
                        }
                      />
                    </td>
                    <td className="px-4 py-2 text-xs font-mono text-ink-500">
                      {row.custom_params ? (
                        JSON.stringify(row.custom_params)
                      ) : (
                        <span className="text-ink-500 dark:text-ink-400">{t('modelLibrary.defaults')}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
