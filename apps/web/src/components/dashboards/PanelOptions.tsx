/** Display options of one panel: conditional formats, calculations, gauge range, map region, combo lines, click behaviour, staleness, phone layout. */
import { useTranslation } from 'react-i18next';
import { Trash2 } from 'lucide-react';
import type {
  ClickAction,
  DashboardCalc,
  DashboardPanelSpec,
  DashboardSchema,
  DrillTo,
  FormatOp,
  FormatRule,
  MapRegion,
  Tone,
} from '@/api/dashboardTypes';
import { GROUPED_KINDS } from '@/components/dashboards/dashboards.helpers';
import { cleanMobile, toneColor, TONES } from '@/components/dashboards/depth.helpers';
import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { Select } from '@/components/ui/Select';

const INPUT = 'mt-1 w-full rounded-lg border border-ink-300 bg-white px-3 py-2 text-sm dark:border-ink-600 dark:bg-ink-900';
const OPS: FormatOp[] = ['gt', 'gte', 'lt', 'lte', 'eq', 'ne', 'between'];
const DEFAULT_MAX_RULES = 6;
const DEFAULT_MAX_CALCS = 5;

export interface PanelOptionsProps {
  panel: DashboardPanelSpec;
  set: (patch: Partial<DashboardPanelSpec>) => void;
  schema?: DashboardSchema | null;
  calcs: readonly DashboardCalc[];
  dashboards: ReadonlyArray<{ id: string; name: string }>;
  /** Numeric columns of the last render of this panel (to pick combo lines from). */
  resultSeries?: readonly string[];
  /** Columns of the panel's last render (to name a column in a format rule). */
  resultColumns?: readonly string[];
}

export function PanelOptions({ panel, set, schema, calcs, dashboards, resultSeries, resultColumns }: PanelOptionsProps) {
  const { t } = useTranslation('dashboardsDepth');
  const isText = panel.kind === 'text';
  const rules = panel.format ?? [];
  const maxRules = schema?.limits.format_rules ?? DEFAULT_MAX_RULES;
  const maxCalcs = DEFAULT_MAX_CALCS;
  const clickable = GROUPED_KINDS.includes(panel.kind) || panel.kind === 'table' || panel.kind === 'heatmap' || panel.kind === 'scatter';
  const clickMode: '' | ClickAction = panel.drill ? 'drill' : (panel.on_click ?? '');

  const setRules = (next: FormatRule[]) => set({ format: next.length ? next : undefined });
  const patchRule = (i: number, patch: Partial<FormatRule>) => setRules(rules.map((r, k) => (k === i ? { ...r, ...patch } : r)));
  const setClick = (mode: '' | ClickAction) => {
    if (mode === '') set({ on_click: undefined, drill: undefined });
    else if (mode === 'cross_filter') set({ on_click: 'cross_filter', drill: undefined });
    else set({ on_click: 'drill', drill: panel.drill ?? { to: 'rows' } });
  };
  const toggleCalc = (id: string) => {
    const cur = panel.calc ?? [];
    const next = cur.includes(id) ? cur.filter((c) => c !== id) : [...cur, id].slice(0, maxCalcs);
    set({ calc: next.length ? next : undefined });
  };

  return (
    <fieldset className="space-y-4 rounded-xl border border-ink-200 p-3 dark:border-ink-700">
      <legend className="px-1 text-sm font-medium">{t('options.title')}</legend>

      {!isText ? (
        <div className="space-y-2">
          <h4 className="flex items-center gap-1 text-sm font-medium">
            {t('format.title')}
            <HelpTip id="bidash.formatRules" />
          </h4>
          {rules.map((r, i) => (
            <div key={i} className="flex flex-wrap items-end gap-2 rounded-lg bg-ink-50 p-2 dark:bg-ink-800">
              <div>
                <HelpLabel htmlFor={`fr-col-${i}`} help="bidash.formatColumn">
                  {t('format.column')}
                </HelpLabel>
                <input id={`fr-col-${i}`} className="input w-36" list={`fr-cols-${i}`} value={r.column ?? ''} placeholder={t('format.anyColumn')} onChange={(e) => patchRule(i, { column: e.target.value || undefined })} />
                <datalist id={`fr-cols-${i}`}>
                  {(resultColumns ?? []).map((c) => (
                    <option key={c} value={c} />
                  ))}
                </datalist>
              </div>
              <div>
                <HelpLabel htmlFor={`fr-op-${i}`} help="bidash.formatOp">
                  {t('format.op')}
                </HelpLabel>
                <Select
                  id={`fr-op-${i}`}
                  value={r.op}
                  onChange={(v) => {
                    const op = v as FormatOp;
                    const num = Array.isArray(r.value) ? (r.value[0] ?? 0) : r.value;
                    patchRule(i, { op, value: op === 'between' ? [num, num + 1] : num });
                  }}
                  options={OPS.map((o) => ({ value: o, label: t(`format.ops.${o}`) }))}
                />
              </div>
              <div>
                <HelpLabel htmlFor={`fr-val-${i}`} help="bidash.formatValue">
                  {t('format.value')}
                </HelpLabel>
                {r.op === 'between' && Array.isArray(r.value) ? (
                  <span className="flex items-center gap-1">
                    <input id={`fr-val-${i}`} type="number" className="input w-24" aria-label={t('format.from')} value={r.value[0]} onChange={(e) => patchRule(i, { value: [Number(e.target.value), (r.value as [number, number])[1]] })} />
                    <input type="number" className="input w-24" aria-label={t('format.to')} value={r.value[1]} onChange={(e) => patchRule(i, { value: [(r.value as [number, number])[0], Number(e.target.value)] })} />
                  </span>
                ) : (
                  <input id={`fr-val-${i}`} type="number" className="input w-28" value={Array.isArray(r.value) ? (r.value[0] ?? 0) : r.value} onChange={(e) => patchRule(i, { value: Number(e.target.value) })} />
                )}
              </div>
              <div>
                <HelpLabel htmlFor={`fr-tone-${i}`} help="bidash.formatTone">
                  {t('format.tone')}
                </HelpLabel>
                <span className="flex items-center gap-2">
                  <span className="inline-block h-4 w-4 rounded-full border border-ink-300" style={{ background: toneColor(r.tone, schema) }} aria-hidden="true" />
                  <Select id={`fr-tone-${i}`} value={r.tone} onChange={(v) => patchRule(i, { tone: v as Tone })} options={TONES.map((k) => ({ value: k, label: t(`tones.${k}`) }))} />
                </span>
              </div>
              <button type="button" className="btn-secondary" aria-label={t('format.remove', { n: i + 1 })} onClick={() => setRules(rules.filter((_, k) => k !== i))}>
                <Trash2 className="h-4 w-4" aria-hidden />
              </button>
            </div>
          ))}
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className="btn-secondary" disabled={rules.length >= maxRules} onClick={() => setRules([...rules, { op: 'gt', value: 0, tone: 'good' }])}>
              {t('format.add')}
            </button>
            <span className="text-xs text-ink-500">{t('format.limit', { used: rules.length, max: maxRules })}</span>
          </div>
        </div>
      ) : null}

      {!isText && calcs.length > 0 ? (
        <fieldset>
          <legend className="flex items-center gap-1 text-sm font-medium">
            {t('panelCalc.title')}
            <HelpTip id="bidash.panelCalc" />
          </legend>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
            {calcs.map((c) => (
              <label key={c.id} className="inline-flex items-center gap-1.5 text-sm">
                <input type="checkbox" checked={panel.calc?.includes(c.id) ?? false} onChange={() => toggleCalc(c.id)} />
                {c.label || c.id}
              </label>
            ))}
          </div>
        </fieldset>
      ) : null}

      {panel.kind === 'gauge' ? (
        <div className="grid grid-cols-2 gap-3">
          <div>
            <HelpLabel htmlFor="po-gmin" help="bidash.gaugeRange">
              {t('gauge.min')}
            </HelpLabel>
            <input id="po-gmin" type="number" className={INPUT} value={panel.gauge?.min ?? 0} onChange={(e) => set({ gauge: { min: Number(e.target.value), max: panel.gauge?.max ?? 100 } })} />
          </div>
          <div>
            <HelpLabel htmlFor="po-gmax" help="bidash.gaugeRange">
              {t('gauge.max')}
            </HelpLabel>
            <input id="po-gmax" type="number" className={INPUT} value={panel.gauge?.max ?? 100} onChange={(e) => set({ gauge: { min: panel.gauge?.min ?? 0, max: Number(e.target.value) } })} />
          </div>
          {(panel.gauge?.max ?? 100) <= (panel.gauge?.min ?? 0) ? (
            <p role="alert" className="col-span-2 text-xs text-danger-700 dark:text-danger-400">
              {t('gauge.invalid')}
            </p>
          ) : null}
        </div>
      ) : null}

      {panel.kind === 'map' ? (
        <div>
          <HelpLabel htmlFor="po-map" help="bidash.mapRegion">
            {t('map.region')}
          </HelpLabel>
          <Select
            id="po-map"
            value={panel.map_region ?? 'world'}
            onChange={(v) => set({ map_region: v as MapRegion })}
            options={(schema?.map_regions ?? ['world', 'us']).map((r) => ({ value: r, label: t(`map.regions.${r}`) }))}
          />
          <p className="mt-1 text-xs text-ink-500">{t('map.hint')}</p>
        </div>
      ) : null}

      {panel.kind === 'combo' ? (
        <fieldset>
          <legend className="flex items-center gap-1 text-sm font-medium">
            {t('combo.title')}
            <HelpTip id="bidash.comboLines" />
          </legend>
          {resultSeries && resultSeries.length ? (
            <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
              {resultSeries.map((s) => (
                <label key={s} className="inline-flex items-center gap-1.5 text-sm">
                  <input
                    type="checkbox"
                    checked={panel.line_series?.includes(s) ?? false}
                    onChange={() => {
                      const cur = panel.line_series ?? [];
                      const next = cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s].slice(0, 6);
                      set({ line_series: next.length ? next : undefined });
                    }}
                  />
                  {s}
                </label>
              ))}
            </div>
          ) : (
            <>
              <label className="sr-only" htmlFor="po-combo">
                {t('combo.title')}
              </label>
              <input id="po-combo" className={INPUT} value={(panel.line_series ?? []).join(', ')} placeholder={t('combo.placeholder')} onChange={(e) => {
                const list = e.target.value.split(',').map((x) => x.trim()).filter(Boolean).slice(0, 6);
                set({ line_series: list.length ? list : undefined });
              }} />
              <p className="mt-1 text-xs text-ink-500">{t('combo.hint')}</p>
            </>
          )}
        </fieldset>
      ) : null}

      {!isText && clickable ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <HelpLabel htmlFor="po-click" help="bidash.onClick">
              {t('click.title')}
            </HelpLabel>
            <Select
              id="po-click"
              value={clickMode}
              onChange={(v) => setClick(v as '' | ClickAction)}
              options={[
                { value: '', label: t('click.none') },
                { value: 'cross_filter', label: t('click.cross_filter') },
                { value: 'drill', label: t('click.drill') },
              ]}
            />
          </div>
          {clickMode === 'drill' ? (
            <div>
              <HelpLabel htmlFor="po-drill" help="bidash.drillTo">
                {t('click.drillTo')}
              </HelpLabel>
              <Select
                id="po-drill"
                value={panel.drill?.to ?? 'rows'}
                onChange={(v) => set({ drill: v === 'dashboard' ? { to: 'dashboard', dashboard_id: panel.drill?.dashboard_id } : { to: v as DrillTo } })}
                options={(schema?.drill_targets ?? ['dashboard', 'explore', 'rows']).map((d) => ({ value: d, label: t(`click.to.${d}`) }))}
              />
            </div>
          ) : null}
          {clickMode === 'drill' && panel.drill?.to === 'dashboard' ? (
            <div className="sm:col-span-2">
              <HelpLabel htmlFor="po-drill-dash" help="bidash.drillDashboard">
                {t('click.dashboard')}
              </HelpLabel>
              <Select
                id="po-drill-dash"
                value={panel.drill.dashboard_id ?? ''}
                onChange={(v) => set({ drill: { to: 'dashboard', ...(v ? { dashboard_id: v } : {}) } })}
                options={[{ value: '', label: t('click.pickDashboard') }, ...dashboards.map((d) => ({ value: d.id, label: d.name }))]}
              />
              {!panel.drill.dashboard_id ? (
                <p className="mt-1 text-xs text-warn-700 dark:text-warn-400">{t('click.dashboardMissing')}</p>
              ) : null}
            </div>
          ) : null}
          {clickMode ? <p className="text-xs text-ink-500 sm:col-span-2">{t('click.hint')}</p> : null}
        </div>
      ) : null}

      {!isText ? (
        <div>
          <HelpLabel htmlFor="po-stale" help="bidash.staleAfter">
            {t('stale.title')}
          </HelpLabel>
          <input
            id="po-stale"
            type="number"
            min={1}
            max={schema?.limits.stale_hours ?? 8760}
            className={INPUT}
            placeholder={t('stale.placeholder')}
            value={panel.stale_after_hours ?? ''}
            onChange={(e) => {
              const n = Math.floor(Number(e.target.value));
              set({ stale_after_hours: e.target.value && n >= 1 ? Math.min(n, schema?.limits.stale_hours ?? 8760) : undefined });
            }}
          />
        </div>
      ) : null}

      <div className="grid grid-cols-2 gap-3">
        <div>
          <HelpLabel htmlFor="po-order" help="bidash.mobileOrder">
            {t('phone.order')}
          </HelpLabel>
          <input
            id="po-order"
            type="number"
            min={1}
            max={99}
            className={INPUT}
            placeholder={t('phone.orderPlaceholder')}
            value={panel.mobile?.order ?? ''}
            onChange={(e) => set({ mobile: cleanMobile(e.target.value ? Math.floor(Number(e.target.value)) : null, panel.mobile?.hide ?? false) })}
          />
        </div>
        <div className="flex items-end gap-1 pb-2">
          <label className="inline-flex items-center gap-1.5 text-sm">
            <input type="checkbox" checked={panel.mobile?.hide ?? false} onChange={(e) => set({ mobile: cleanMobile(panel.mobile?.order ?? null, e.target.checked) })} />
            {t('phone.hide')}
          </label>
          <HelpTip id="bidash.mobileHide" />
        </div>
      </div>
    </fieldset>
  );
}
