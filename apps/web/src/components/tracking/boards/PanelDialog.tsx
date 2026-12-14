/** Add or edit one dashboard panel: what to draw and which runs it covers. */
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { trackingV2Api } from '@/api/tracking';
import type { Panel, PanelType, RunsSpec } from '@/api/trackingBoards';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';

// eslint-disable-next-line react-refresh/only-export-components
export const PANEL_TYPES: PanelType[] = ['line', 'scatter', 'bar', 'table', 'parallel', 'media', 'markdown'];

const csv = (v: string): string[] =>
  v
    .split(',')
    .map((x) => x.trim())
    .filter(Boolean);

// eslint-disable-next-line react-refresh/only-export-components
export function blankPanel(type: PanelType): Panel {
  const runs: RunsSpec = { run_ids: [], experiment_id: null, filter: '', order_by: [], limit: 10 };
  const base = { id: '', title: '', w: 1 };
  switch (type) {
    case 'line':
      return { ...base, type, runs, metrics: [], x: 'step', smoothing: 0, log_y: false };
    case 'scatter':
      return { ...base, type, runs, x: '', y: '' };
    case 'bar':
      return { ...base, type, runs, metric: '' };
    case 'table':
      return { ...base, type, runs, columns: [] };
    case 'parallel':
      return { ...base, type, runs, columns: [] };
    case 'media':
      return { ...base, type, runs, path: '' };
    default:
      return { ...base, type: 'markdown', text: '' };
  }
}

export function PanelDialog({
  projectId,
  initial,
  onSave,
  onClose,
}: {
  projectId: string;
  initial: Panel;
  onSave: (p: Panel) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation('boards');
  const [p, setP] = useState<Panel>(initial);
  const exps = useQuery({
    queryKey: ['tracking-experiments', projectId],
    queryFn: () => trackingV2Api.experiments({ project_id: projectId }),
  });
  const set = (patch: Record<string, unknown>) => setP({ ...p, ...patch } as Panel);
  const runs: RunsSpec | null = 'runs' in p ? p.runs : null;
  const setRuns = (patch: Partial<RunsSpec>) => runs && set({ runs: { ...runs, ...patch } });
  const fixed = (runs?.run_ids.length ?? 0) > 0;

  return (
    <Dialog
      open
      onClose={onClose}
      title={t(`panelType.${p.type}`)}
      footer={
        <>
          <Button onClick={onClose}>{t('actions.cancel')}</Button>
          <Button variant="primary" onClick={() => onSave(p)}>
            {t('actions.apply')}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <label className="field">
          <span className="muted small">{t('panel.title')}</span>
          <input className="input" value={p.title} maxLength={120} onChange={(e) => set({ title: e.target.value })} />
        </label>
        <label className="field">
          <span className="muted small">{t('panel.width')}</span>
          <select className="input" value={p.w} onChange={(e) => set({ w: Number(e.target.value) })}>
            {[1, 2, 3].map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
        </label>
        {runs && (
          <fieldset className="space-y-2 rounded-lg border border-ink-200 p-3 dark:border-ink-800">
            <legend className="px-1 text-xs font-medium">{t('panel.runs')}</legend>
            <label className="field">
              <span className="muted small">{t('panel.fixedRuns')}</span>
              <input
                className="input"
                value={runs.run_ids.join(', ')}
                placeholder="id1, id2"
                onChange={(e) => setRuns({ run_ids: csv(e.target.value).slice(0, 20) })}
              />
              <span className="hint">{t('panel.fixedRunsHint')}</span>
            </label>
            {!fixed && (
              <>
                <label className="field">
                  <span className="muted small">{t('panel.experiment')}</span>
                  <select
                    className="input"
                    value={runs.experiment_id ?? ''}
                    onChange={(e) => setRuns({ experiment_id: e.target.value || null })}
                  >
                    <option value="">{t('panel.pickExperiment')}</option>
                    {(exps.data ?? []).map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span className="muted small">{t('panel.filter')}</span>
                  <input
                    className="input"
                    value={runs.filter ?? ''}
                    placeholder="metrics.auc > 0.8"
                    onChange={(e) => setRuns({ filter: e.target.value })}
                  />
                </label>
                <label className="field">
                  <span className="muted small">{t('panel.orderBy')}</span>
                  <input
                    className="input"
                    value={(runs.order_by ?? []).join(', ')}
                    placeholder="metrics.auc DESC"
                    onChange={(e) => setRuns({ order_by: csv(e.target.value).slice(0, 3) })}
                  />
                </label>
                <label className="field">
                  <span className="muted small">{t('panel.limit')}</span>
                  <input
                    className="input"
                    type="number"
                    min={1}
                    max={20}
                    value={runs.limit ?? 10}
                    onChange={(e) => setRuns({ limit: Math.min(20, Math.max(1, Number(e.target.value) || 1)) })}
                  />
                </label>
              </>
            )}
          </fieldset>
        )}
        {p.type === 'line' && (
          <>
            <label className="field">
              <span className="muted small">{t('panel.metrics')}</span>
              <input className="input" value={p.metrics.join(', ')} placeholder="loss, val_loss" onChange={(e) => set({ metrics: csv(e.target.value).slice(0, 6) })} />
            </label>
            <label className="field">
              <span className="muted small">{t('panel.xAxis')}</span>
              <select className="input" value={p.x} onChange={(e) => set({ x: e.target.value })}>
                <option value="step">{t('panel.xStep')}</option>
                <option value="time">{t('panel.xTime')}</option>
              </select>
            </label>
            <label className="field">
              <span className="muted small">{t('panel.smoothing')}</span>
              <input className="input" type="number" min={0} max={0.99} step={0.05} value={p.smoothing} onChange={(e) => set({ smoothing: Math.min(0.99, Math.max(0, Number(e.target.value) || 0)) })} />
            </label>
            <label className="inline-flex items-center gap-2 text-sm">
              <input type="checkbox" checked={p.log_y} onChange={(e) => set({ log_y: e.target.checked })} />
              {t('panel.logY')}
            </label>
          </>
        )}
        {p.type === 'scatter' && (
          <>
            <label className="field">
              <span className="muted small">{t('panel.xColumn')}</span>
              <input className="input" value={p.x} placeholder="params.lr" onChange={(e) => set({ x: e.target.value.trim() })} />
            </label>
            <label className="field">
              <span className="muted small">{t('panel.yColumn')}</span>
              <input className="input" value={p.y} placeholder="metrics.auc" onChange={(e) => set({ y: e.target.value.trim() })} />
              <span className="hint">{t('panel.columnHint')}</span>
            </label>
          </>
        )}
        {p.type === 'bar' && (
          <label className="field">
            <span className="muted small">{t('panel.metric')}</span>
            <input className="input" value={p.metric} placeholder="auc" onChange={(e) => set({ metric: e.target.value.trim() })} />
          </label>
        )}
        {(p.type === 'table' || p.type === 'parallel') && (
          <label className="field">
            <span className="muted small">{t('panel.columns')}</span>
            <input className="input" value={p.columns.join(', ')} placeholder="params.lr, metrics.auc, tags.team" onChange={(e) => set({ columns: csv(e.target.value).slice(0, 30) })} />
            <span className="hint">{t('panel.columnHint')}</span>
          </label>
        )}
        {p.type === 'media' && (
          <label className="field">
            <span className="muted small">{t('panel.filePath')}</span>
            <input className="input" value={p.path} placeholder="plots/roc.png" onChange={(e) => set({ path: e.target.value.trim() })} />
            <span className="hint">{t('panel.filePathHint')}</span>
          </label>
        )}
        {p.type === 'markdown' && (
          <label className="field">
            <span className="muted small">{t('panel.text')}</span>
            <textarea className="input min-h-24" value={p.text} maxLength={20000} onChange={(e) => set({ text: e.target.value })} />
          </label>
        )}
      </div>
    </Dialog>
  );
}
