/**
 * /workspaces/:wsId/runs/charts/:dashId: one run-chart board. Panels draw live numbers (refreshed every 15 s); an editor
 * adds, edits, reorders and removes panels and saves the layout.
 */
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { ArrowDown, ArrowUp, Pencil, Plus, Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trackingBoardsApi, type Panel, type PanelType } from '@/api/trackingBoards';
import { blankPanel, PANEL_TYPES, PanelDialog } from '@/components/tracking/boards/PanelDialog';
import { PanelView } from '@/components/tracking/boards/PanelView';
import { PageHeader } from '@/components/ui/PageHeader';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { useLeaveGuard } from '@/hooks/useLeaveGuard';
import { useProjectAccess } from '@/hooks/useProjectAccess';

const SPAN = { 1: 'md:col-span-1', 2: 'md:col-span-2', 3: 'md:col-span-3' } as const;

export function RunBoardView() {
  const { t } = useTranslation('boards');
  const { wsId = '', dashId = '' } = useParams<{ wsId: string; dashId: string }>();
  const qc = useQueryClient();
  const dash = useQuery({ queryKey: ['tracking-dashboard', dashId], queryFn: () => trackingBoardsApi.getDashboard(dashId), enabled: !!dashId });
  const data = useQuery({
    queryKey: ['tracking-dashboard-data', dashId, dash.data?.updated_at],
    queryFn: () => trackingBoardsApi.dashboardData(dashId),
    enabled: !!dash.data,
    refetchInterval: 15000,
  });
  const { canEdit } = useProjectAccess(dash.data?.project_id);
  const [panels, setPanels] = useState<Panel[]>([]);
  const [dirty, setDirty] = useState(false);
  const [editing, setEditing] = useState<{ index: number; panel: Panel } | null>(null);
  const [addType, setAddType] = useState<PanelType>('line');
  const guard = useLeaveGuard(dirty && canEdit);

  useEffect(() => {
    if (dash.data && !dirty) setPanels(dash.data.panels);
  }, [dash.data, dirty]);

  const save = useMutation({
    mutationFn: () => trackingBoardsApi.saveDashboard(dashId, { panels }),
    onSuccess: (d) => {
      setDirty(false);
      qc.setQueryData(['tracking-dashboard', dashId], d);
    },
  });

  if (dash.isLoading) return <p className="py-6 text-sm text-ink-500">{t('states.loading')}</p>;
  if (dash.isError || !dash.data) return <RetryErrorCard error={dash.error} onRetry={() => void dash.refetch()} />;
  const d = dash.data;
  const change = (next: Panel[]) => {
    setPanels(next);
    setDirty(true);
  };
  const move = (i: number, by: number) => {
    const j = i + by;
    if (j < 0 || j >= panels.length) return;
    const next = [...panels];
    [next[i], next[j]] = [next[j]!, next[i]!];
    change(next);
  };

  return (
    <div className="space-y-6">
      <PageHeader
        title={d.name}
        meta={
          <span className="inline-flex flex-wrap items-center gap-x-3">
            {d.description && <span>{d.description}</span>}
            <Link to={`/workspaces/${wsId}/runs/charts`} className="text-accent-600 hover:underline dark:text-accent-400">
              {t('view.all')}
            </Link>
          </span>
        }
        actions={
          canEdit ? (
            <div className="flex flex-wrap items-center gap-2">
              <select className="input" aria-label={t('view.panelType')} value={addType} onChange={(e) => setAddType(e.target.value as PanelType)}>
                {PANEL_TYPES.map((p) => (
                  <option key={p} value={p}>
                    {t(`panelType.${p}`)}
                  </option>
                ))}
              </select>
              <button type="button" className="btn-secondary inline-flex items-center gap-1.5" onClick={() => setEditing({ index: -1, panel: blankPanel(addType) })}>
                <Plus className="h-4 w-4" aria-hidden />
                {t('view.addPanel')}
              </button>
              <button type="button" className="btn-primary" disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
                {save.isPending ? t('view.saving') : t('view.save')}
              </button>
            </div>
          ) : undefined
        }
      />
      {save.isError && (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {errorMessage(save.error)}
        </p>
      )}
      {panels.length === 0 ? (
        <p className="text-sm text-ink-500">{canEdit ? t('view.emptyEdit') : t('view.empty')}</p>
      ) : (
        <div className="grid gap-4 md:grid-cols-3">
          {panels.map((p, i) => (
            <section key={p.id || i} className={`card space-y-2 ${SPAN[(p.w as 1 | 2 | 3) ?? 1]}`} aria-label={p.title || t(`panelType.${p.type}`)}>
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold">{p.title || t(`panelType.${p.type}`)}</h2>
                {canEdit && (
                  <span className="inline-flex gap-1">
                    <button type="button" className="btn-secondary" aria-label={t('view.moveUp')} onClick={() => move(i, -1)}>
                      <ArrowUp className="h-3.5 w-3.5" aria-hidden />
                    </button>
                    <button type="button" className="btn-secondary" aria-label={t('view.moveDown')} onClick={() => move(i, 1)}>
                      <ArrowDown className="h-3.5 w-3.5" aria-hidden />
                    </button>
                    <button type="button" className="btn-secondary" aria-label={t('view.edit')} onClick={() => setEditing({ index: i, panel: p })}>
                      <Pencil className="h-3.5 w-3.5" aria-hidden />
                    </button>
                    <button type="button" className="btn-secondary" aria-label={t('view.remove')} onClick={() => change(panels.filter((_, k) => k !== i))}>
                      <Trash2 className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  </span>
                )}
              </div>
              <PanelView panel={p} data={p.id ? data.data?.panels[p.id] : undefined} />
            </section>
          ))}
        </div>
      )}
      <ConfirmDialog
        open={guard.asking}
        title={t('view.leave.title')}
        body={t('view.leave.body')}
        confirmLabel={t('view.leave.confirm')}
        onConfirm={guard.leave}
        onClose={guard.stay}
      />
      {editing && (
        <PanelDialog
          projectId={d.project_id}
          initial={editing.panel}
          onClose={() => setEditing(null)}
          onSave={(p) => {
            change(editing.index < 0 ? [...panels, p] : panels.map((x, k) => (k === editing.index ? p : x)));
            setEditing(null);
          }}
        />
      )}
    </div>
  );
}
