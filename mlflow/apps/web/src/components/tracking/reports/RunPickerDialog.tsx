/** Choose runs of a project (search by name) for a report block. */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { projectsApi } from '@/api/endpoints';
import { MAX_COMPARE_RUNS, quoteFilterValue, trackingReportsApi } from '@/api/trackingReports';
import { Dialog } from '@/components/Dialog';
import { Select } from '@/components/ui/Select';
import { formatDateTime } from '@/i18n/format';

export interface RunPickerDialogProps {
  open: boolean;
  wsId: string;
  /** Runs the block already uses. */
  selected: readonly string[];
  /** Project to start in (the report's project, when it has one). */
  defaultProjectId?: string | null;
  onClose: () => void;
  onConfirm: (runIds: string[]) => void;
}

export function RunPickerDialog({ open, wsId, selected, defaultProjectId, onClose, onConfirm }: RunPickerDialogProps) {
  const { t } = useTranslation('reports');
  const [projectId, setProjectId] = useState(defaultProjectId ?? '');
  const [q, setQ] = useState('');
  const [chosen, setChosen] = useState<string[]>([...selected]);

  useEffect(() => {
    if (open) {
      setChosen([...selected]);
      setQ('');
    }
    // Only when the dialog opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const projects = useQuery({
    queryKey: ['projects', wsId],
    queryFn: () => projectsApi.list(wsId),
    enabled: open && !!wsId,
  });
  const pid = projectId || projects.data?.[0]?.id || '';
  const runs = useQuery({
    queryKey: ['tracking-run-search', pid, q],
    queryFn: () =>
      trackingReportsApi.searchRuns({
        project_id: pid,
        filter: q.trim() ? `attributes.run_name ILIKE ${quoteFilterValue(`%${q.trim()}%`)}` : undefined,
        order_by: ['attributes.start_time DESC'],
        max_results: 50,
        include: [],
      }),
    enabled: open && !!pid,
  });

  const toggle = (id: string) =>
    setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : c.length >= MAX_COMPARE_RUNS ? c : [...c, id]));

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={t('picker.title')}
      description={t('picker.description', { max: MAX_COMPARE_RUNS })}
      footer={
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm text-ink-500" aria-live="polite">
            {t('picker.chosen', { count: chosen.length })}
          </span>
          <div className="flex gap-2">
            <button type="button" className="btn-secondary" onClick={onClose}>
              {t('actions.cancel')}
            </button>
            <button type="button" className="btn-primary" onClick={() => onConfirm(chosen)}>
              {t('picker.use')}
            </button>
          </div>
        </div>
      }
    >
      <div className="space-y-3">
        <div className="flex flex-wrap gap-3">
          <div className="min-w-[10rem]">
            <HelpLabel htmlFor="rp-project" help="workspace.project">
              {t('picker.project')}
            </HelpLabel>
            <Select
              id="rp-project"
              value={pid}
              onChange={setProjectId}
              options={(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))}
            />
          </div>
          <div className="min-w-[10rem] flex-1">
            <HelpLabel htmlFor="rp-search" help="runs.rpSearch">
              {t('picker.search')}
            </HelpLabel>
            <input id="rp-search" className="input w-full" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
        {runs.isLoading ? (
          <p className="text-sm text-ink-500">{t('states.loading')}</p>
        ) : runs.isError ? (
          <p role="alert" className="text-sm text-danger-600">
            {t('picker.failed')}
          </p>
        ) : (runs.data?.runs ?? []).length === 0 ? (
          <p className="text-sm text-ink-500">{t('picker.none')}</p>
        ) : (
          <ul className="max-h-72 divide-y divide-ink-100 overflow-y-auto rounded border border-ink-200 dark:divide-ink-800 dark:border-ink-800">
            {runs.data!.runs.map((r) => {
              const on = chosen.includes(r.id);
              return (
                <li key={r.id}>
                  <label className="flex cursor-pointer items-center gap-3 px-3 py-2 text-sm hover:bg-ink-50 dark:hover:bg-ink-800/50">
                    <input
                      type="checkbox"
                      checked={on}
                      disabled={!on && chosen.length >= MAX_COMPARE_RUNS}
                      onChange={() => toggle(r.id)}
                    />
                    <span className="min-w-0 flex-1 truncate">{r.name || r.id.slice(0, 8)}</span>
                    <span className="shrink-0 text-xs text-ink-500">{r.started_at ? formatDateTime(r.started_at) : ''}</span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </Dialog>
  );
}
