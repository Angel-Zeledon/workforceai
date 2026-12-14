/** "Run as job": parameters form from the notebook's `parameters` cell, runs table. */

import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { notebookMgmtApi } from '@/api/notebookServers';
import type { NotebookParameter, NotebookRun } from '@/api/types';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { RunStatusPill } from '@/components/ui/StatusPill';
import { formatDateTime } from '@/i18n/format';

export const RUN_POLL_MS = 4000;

function initial(p: NotebookParameter): string {
  if (p.type === 'boolean') return p.default ? 'true' : 'false';
  if (p.default == null) return '';
  return typeof p.default === 'string' ? p.default : JSON.stringify(p.default);
}

/** Text typed in the form -> the JSON value the parameter's type expects. */
// eslint-disable-next-line react-refresh/only-export-components
export function coerce(p: NotebookParameter, raw: string): unknown {
  switch (p.type) {
    case 'boolean':
      return raw === 'true';
    case 'integer':
      return Number.parseInt(raw, 10);
    case 'number':
      return Number(raw);
    case 'array':
    case 'object':
      return JSON.parse(raw);
    default:
      return raw;
  }
}

export function RunJobDialog({
  notebookId,
  open,
  canEdit,
  onClose,
}: {
  notebookId: string;
  open: boolean;
  canEdit: boolean;
  onClose: () => void;
}) {
  const { t } = useTranslation('nbservers');
  const qc = useQueryClient();
  const [values, setValues] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);

  const params = useQuery({
    queryKey: ['notebook-params', notebookId],
    queryFn: () => notebookMgmtApi.parameters(notebookId),
    enabled: open && !!notebookId,
  });
  const runs = useQuery({
    queryKey: ['notebook-runs', notebookId],
    queryFn: () => notebookMgmtApi.runs(notebookId),
    enabled: open && !!notebookId,
    refetchInterval: (q) =>
      (q.state.data ?? []).some((r) => r.status === 'queued' || r.status === 'running')
        ? RUN_POLL_MS
        : false,
  });

  useEffect(() => {
    if (!params.data) return;
    const next: Record<string, string> = {};
    for (const [k, p] of Object.entries(params.data.parameters)) next[k] = initial(p);
    setValues(next);
  }, [params.data]);

  const refresh = () => void qc.invalidateQueries({ queryKey: ['notebook-runs', notebookId] });
  const submit = useMutation({
    mutationFn: (body: Record<string, unknown>) => notebookMgmtApi.submitRun(notebookId, { parameters: body }),
    onSuccess: refresh,
  });
  const cancel = useMutation({ mutationFn: (id: string) => notebookMgmtApi.cancelRun(id), onSuccess: refresh });

  const onSubmit = () => {
    setFormError(null);
    const out: Record<string, unknown> = {};
    for (const [k, p] of Object.entries(params.data?.parameters ?? {})) {
      try {
        const v = coerce(p, values[k] ?? '');
        if (typeof v === 'number' && Number.isNaN(v)) throw new Error('nan');
        out[k] = v;
      } catch {
        setFormError(t('runs.badValue', { name: k }));
        return;
      }
    }
    submit.mutate(out);
  };

  const download = async (run: NotebookRun) => {
    const blob = await notebookMgmtApi.runOutput(run.id);
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `run-${run.id.slice(0, 8)}.ipynb`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const entries = Object.entries(params.data?.parameters ?? {});
  return (
    <Dialog open={open} onClose={onClose} title={t('runs.title')} size="lg">
      <div className="space-y-4">
        <p className="text-sm text-ink-600 dark:text-ink-300">{t('runs.intro')}</p>
        {params.isError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(params.error)}
          </p>
        )}
        {params.data && entries.length === 0 && (
          <p className="text-sm text-ink-500">{t('runs.noParameters')}</p>
        )}
        {entries.length > 0 && (
          <form
            className="grid gap-3 sm:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              onSubmit();
            }}
          >
            {entries.map(([name, p]) => (
              <HelpLabel key={name} help="data.nbJobParam" label={<span className="muted small">
                  {name} <span className="text-ink-400">({p.type})</span>
                </span>} className="field">
                {p.type === 'boolean' ? (
                  <select
                    className="input w-full"
                    value={values[name] ?? 'false'}
                    onChange={(e) => setValues({ ...values, [name]: e.target.value })}
                  >
                    <option value="true">{t('runs.yes')}</option>
                    <option value="false">{t('runs.no')}</option>
                  </select>
                ) : (
                  <input
                    className="input w-full"
                    value={values[name] ?? ''}
                    onChange={(e) => setValues({ ...values, [name]: e.target.value })}
                  />
                )}
              </HelpLabel>
            ))}
          </form>
        )}
        {formError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {formError}
          </p>
        )}
        {submit.isError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(submit.error)}
          </p>
        )}
        {canEdit && (
          <div className="flex justify-end">
            <Button variant="primary" disabled={!params.data || submit.isPending} onClick={onSubmit}>
              {submit.isPending ? t('runs.submitting') : t('runs.submit')}
            </Button>
          </div>
        )}

        <h3 className="text-sm font-semibold">{t('runs.history')}</h3>
        {runs.data && runs.data.length === 0 && <p className="text-sm text-ink-500">{t('runs.empty')}</p>}
        {runs.data && runs.data.length > 0 && (
          <table className="w-full text-sm">
            <thead className="text-left text-ink-500">
              <tr>
                <th className="py-1 font-medium">{t('runs.status')}</th>
                <th className="py-1 font-medium">{t('runs.started')}</th>
                <th className="py-1" />
              </tr>
            </thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.id} className="border-t border-ink-200 dark:border-ink-800">
                  <td className="py-1">
                    <RunStatusPill status={r.status} />
                    {r.error && <span className="ml-2 text-xs text-danger-700 dark:text-danger-400">{r.error}</span>}
                  </td>
                  <td className="py-1">{r.created_at ? formatDateTime(r.created_at) : '-'}</td>
                  <td className="py-1 text-right">
                    {r.has_output && (
                      <Button onClick={() => void download(r)}>{t('runs.download')}</Button>
                    )}
                    {canEdit && (r.status === 'queued' || r.status === 'running') && (
                      <Button disabled={cancel.isPending} onClick={() => cancel.mutate(r.id)}>
                        {t('runs.cancel')}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {cancel.isError && (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {errorMessage(cancel.error)}
          </p>
        )}
      </div>
    </Dialog>
  );
}
