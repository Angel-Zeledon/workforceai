/** Create form of a sweep: tool, base params, axes, method, output metric and where it runs. */
import { Plus, Trash2 } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import type { AxisMode, ScienceCatalog, ScienceLimits, SweepAxis, SweepCreate, SweepMethod } from '@/api/science';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatInteger } from '@/i18n/format';
import { langOf, loc } from './localized';
import { INPUT } from './styles';
import { estimatePoints } from './sweepMath';

export interface SweepSeed {
  tool: string;
  params: Record<string, unknown>;
  metrics?: string[];
}

interface AxisRow {
  param: string;
  mode: AxisMode;
  values: string;
  start: string;
  stop: string;
  count: string;
}

const emptyAxis = (param: string): AxisRow => ({ param, mode: 'linear', values: '', start: '', stop: '', count: '5' });

function toAxis(r: AxisRow, method: SweepMethod): SweepAxis {
  const mode: AxisMode = method !== 'grid' && r.mode === 'values' ? 'linear' : r.mode;
  if (mode === 'values') return { param: r.param, mode, values: r.values.split(/[\s,;]+/).filter(Boolean).map(Number).filter(Number.isFinite) };
  return { param: r.param, mode, start: Number(r.start), stop: Number(r.stop), count: Number(r.count) };
}

const METHODS: SweepMethod[] = ['grid', 'lhs', 'sobol', 'random'];

export function SweepForm({
  catalog,
  limits,
  seed,
  busy,
  error,
  onCreate,
}: {
  catalog: ScienceCatalog;
  limits: ScienceLimits | undefined;
  seed: SweepSeed | null;
  busy: boolean;
  error: unknown;
  onCreate: (body: SweepCreate) => void;
}) {
  const { t, i18n } = useTranslation('science');
  const lang = langOf(i18n.language);
  const [tool, setTool] = useState(seed?.tool ?? catalog.tools[0]?.id ?? '');
  const [name, setName] = useState('');
  const [method, setMethod] = useState<SweepMethod>('grid');
  const [samples, setSamples] = useState('20');
  const [metric, setMetric] = useState('');
  const [backend, setBackend] = useState<'local' | 'agents'>('local');
  const [rows, setRows] = useState<AxisRow[]>([]);
  const def = catalog.tools.find((x) => x.id === tool);
  const numeric = useMemo(() => (def?.params ?? []).filter((p) => p.kind === 'number' || p.kind === 'integer'), [def]);
  const base = seed && seed.tool === tool ? seed.params : (def?.example ?? {});
  const axes = rows.filter((r) => r.param).map((r) => toAxis(r, method));
  const n = estimatePoints(method, axes, Number(samples) || 0);
  const cap = limits?.sweep_points ?? null;
  const over = cap != null && n > cap;
  const valid =
    !!def && axes.length > 0 && n > 0 && !over && axes.every((a) => (a.mode === 'values' ? (a.values?.length ?? 0) > 0 : Number.isFinite(a.start) && Number.isFinite(a.stop) && (a.count ?? 0) >= 1 && (a.mode !== 'log' || ((a.start ?? 0) > 0 && (a.stop ?? 0) > 0))));
  const setRow = (i: number, p: Partial<AxisRow>) => setRows(rows.map((r, k) => (k === i ? { ...r, ...p } : r)));
  const used = new Set(rows.map((r) => r.param));
  const modes: AxisMode[] = method === 'grid' ? ['values', 'linear', 'log'] : ['linear', 'log'];

  return (
    <form
      className="card space-y-4"
      aria-label={t('sweeps.createTitle')}
      onSubmit={(e) => {
        e.preventDefault();
        if (!valid) return;
        onCreate({
          name: name.trim() || `${loc(def?.title, lang)} sweep`,
          tool,
          base_params: base,
          axes,
          method,
          ...(method !== 'grid' ? { samples: Number(samples), seed: 0 } : {}),
          output_metric: metric.trim() || null,
          backend,
        });
      }}
    >
      <h3 className="text-base font-semibold">{t('sweeps.createTitle')}</h3>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <label className="mb-1 block text-[13px] font-semibold" htmlFor="sw-tool">
            {t('sweeps.tool')}
          </label>
          <Select
            id="sw-tool"
            value={tool}
            onChange={(v) => {
              setTool(v);
              setRows([]);
            }}
            options={catalog.tools.map((x) => ({ value: x.id, label: loc(x.title, lang) }))}
          />
        </div>
        <div>
          <label className="mb-1 block text-[13px] font-semibold" htmlFor="sw-name">
            {t('sweeps.name')}
          </label>
          <input id="sw-name" className={INPUT} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
      </div>

      <fieldset className="space-y-2">
        <legend className="mb-1 text-[13px] font-semibold">{t('sweeps.axes')}</legend>
        {numeric.length === 0 ? <p className="text-xs text-ink-500 dark:text-ink-400">{t('sweeps.noNumeric')}</p> : null}
        {rows.map((r, i) => (
          <div key={i} className="flex flex-wrap items-end gap-2 rounded-lg border border-ink-200 p-2 dark:border-ink-800" data-testid="axis-row">
            <div className="min-w-[10rem]">
              <label className="mb-1 block text-xs" htmlFor={`sw-ax-${i}`}>
                {t('sweeps.param')}
              </label>
              <Select
                id={`sw-ax-${i}`}
                value={r.param}
                onChange={(v) => setRow(i, { param: v })}
                options={numeric.filter((p) => p.name === r.param || !used.has(p.name)).map((p) => ({ value: p.name, label: loc(p.label, lang) }))}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs" htmlFor={`sw-mode-${i}`}>
                {t('sweeps.mode')}
              </label>
              <Select id={`sw-mode-${i}`} value={modes.includes(r.mode) ? r.mode : 'linear'} onChange={(v) => setRow(i, { mode: v as AxisMode })} options={modes.map((m) => ({ value: m, label: t(`sweeps.modes.${m}`) }))} />
            </div>
            {(method === 'grid' && r.mode === 'values') ? (
              <div className="min-w-[10rem] flex-1">
                <label className="mb-1 block text-xs" htmlFor={`sw-vals-${i}`}>
                  {t('sweeps.values')}
                </label>
                <input id={`sw-vals-${i}`} className={`${INPUT} font-mono`} value={r.values} placeholder="0.1, 0.2, 0.5" onChange={(e) => setRow(i, { values: e.target.value })} />
              </div>
            ) : (
              <>
                {((method === 'grid' ? ['start', 'stop', 'count'] : ['start', 'stop']) as ('start' | 'stop' | 'count')[]).map((k) => (
                  <div key={k} className="w-24">
                    <label className="mb-1 block text-xs" htmlFor={`sw-${k}-${i}`}>
                      {(t as unknown as (k: string, o?: Record<string, unknown>) => string)(`sweeps.${k}`)}
                    </label>
                    <input id={`sw-${k}-${i}`} inputMode="decimal" className={INPUT} value={r[k]} onChange={(e) => setRow(i, { [k]: e.target.value })} />
                  </div>
                ))}
              </>
            )}
            <Button variant="ghost" icon={Trash2} aria-label={t('sweeps.removeAxis')} onClick={() => setRows(rows.filter((_, k) => k !== i))} />
          </div>
        ))}
        <Button icon={Plus} disabled={rows.length >= 3 || numeric.every((p) => used.has(p.name))} onClick={() => setRows([...rows, emptyAxis(numeric.find((p) => !used.has(p.name))?.name ?? '')])}>
          {t('sweeps.addAxis')}
        </Button>
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-3">
        <div>
          <div className="mb-1 flex items-center gap-1">
            <label className="text-[13px] font-semibold" htmlFor="sw-method">
              {t('sweeps.method')}
            </label>
            <HelpTip id="science.sweepMethod" />
          </div>
          <Select id="sw-method" value={method} onChange={(v) => setMethod(v as SweepMethod)} options={METHODS.map((m) => ({ value: m, label: t(`sweeps.methods.${m}`) }))} />
        </div>
        {method !== 'grid' ? (
          <div>
            <label className="mb-1 block text-[13px] font-semibold" htmlFor="sw-samples">
              {t('sweeps.samples')}
            </label>
            <input id="sw-samples" inputMode="numeric" className={INPUT} value={samples} onChange={(e) => setSamples(e.target.value)} />
          </div>
        ) : null}
        <div>
          <label className="mb-1 block text-[13px] font-semibold" htmlFor="sw-metric">
            {t('sweeps.metric')}
          </label>
          <input id="sw-metric" list="sw-metrics" className={INPUT} value={metric} placeholder={t('sweeps.metricPlaceholder')} onChange={(e) => setMetric(e.target.value)} />
          <datalist id="sw-metrics">
            {(seed?.metrics ?? []).map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </div>
        <div>
          <div className="mb-1 flex items-center gap-1">
            <label className="text-[13px] font-semibold" htmlFor="sw-backend">
              {t('sweeps.backend')}
            </label>
            <HelpTip id="science.sweepBackend" />
          </div>
          <Select id="sw-backend" value={backend} onChange={(v) => setBackend(v as 'local' | 'agents')} options={[{ value: 'local', label: t('sweeps.backends.local') }, { value: 'agents', label: t('sweeps.backends.agents') }]} />
        </div>
      </div>

      <p className={`text-sm ${over ? 'text-danger-600 dark:text-danger-400' : 'text-ink-600 dark:text-ink-300'}`} role="status" data-testid="sweep-estimate">
        {cap != null ? t('sweeps.estimateCap', { n: formatInteger(n), cap: formatInteger(cap) }) : t('sweeps.estimate', { n: formatInteger(n) })}
        {over ? ` ${t('sweeps.overCap')}` : ''}
      </p>
      <div className="flex items-center gap-3">
        <Button type="submit" variant="primary" disabled={!valid || busy}>
          {t('sweeps.create')}
        </Button>
        <HelpTip id="science.caps" />
      </div>
      {error ? (
        <p role="alert" className="text-sm text-danger-600 dark:text-danger-400">
          {errorMessage(error)}
        </p>
      ) : null}
    </form>
  );
}
