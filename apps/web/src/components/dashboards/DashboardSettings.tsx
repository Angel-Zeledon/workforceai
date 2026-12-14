/** Dashboard-level editors: the calculated fields and the colour theme. */
import { Trash2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { CalcUnit, DashboardCalc, DashboardSchema, DashboardTheme, PaletteId } from '@/api/dashboardTypes';
import { slugId } from '@/components/dashboards/dashboards.helpers';
import { FALLBACK_COLORS, columnSlug, themeColors } from '@/components/dashboards/depth.helpers';
import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { Select } from '@/components/ui/Select';

const UNITS: CalcUnit[] = ['count', 'money', 'percent', 'other'];
const FALLBACK_THEMES: DashboardSchema['themes'] = (['default', 'ocean', 'forest', 'sunset', 'mono', 'contrast'] as PaletteId[]).map((id) => ({
  id,
  label: { en: id, es: id },
  colors: FALLBACK_COLORS,
}));

export function CalcEditor({
  calcs,
  max,
  onChange,
}: {
  calcs: readonly DashboardCalc[];
  max: number;
  onChange: (next: DashboardCalc[]) => void;
}) {
  const { t } = useTranslation('dashboardsDepth');
  const patch = (i: number, p: Partial<DashboardCalc>) => onChange(calcs.map((c, k) => (k === i ? { ...c, ...p } : c)));
  return (
    <div className="space-y-2">
      <h2 className="flex items-center gap-1 text-sm font-medium">
        {t('calc.title')}
        <HelpTip id="bidash.calcFields" />
      </h2>
      <p className="text-xs text-ink-500">
        {t('calc.rule', { example: 'Net sales', slug: columnSlug('Net sales') })}
      </p>
      {calcs.map((c, i) => (
        <div key={c.id} className="grid grid-cols-1 gap-2 rounded-lg bg-ink-50 p-2 sm:grid-cols-[1fr_2fr_6rem_8rem_auto] dark:bg-ink-800">
          <div>
            <HelpLabel htmlFor={`calc-label-${c.id}`} help="bidash.calcLabel">
              {t('calc.label')}
            </HelpLabel>
            <input id={`calc-label-${c.id}`} className="input w-full" maxLength={60} value={c.label} onChange={(e) => patch(i, { label: e.target.value })} />
          </div>
          <div>
            <HelpLabel htmlFor={`calc-formula-${c.id}`} help="bidash.calcFormula">
              {t('calc.formula')}
            </HelpLabel>
            <input id={`calc-formula-${c.id}`} className="input w-full font-mono" spellCheck={false} maxLength={300} value={c.formula} placeholder="safe_div(net_sales, orders)" onChange={(e) => patch(i, { formula: e.target.value })} />
            <p className="mt-0.5 text-xs text-ink-500">
              {t('calc.id', { id: c.id })}
            </p>
          </div>
          <div>
            <HelpLabel htmlFor={`calc-dec-${c.id}`} help="bidash.calcDecimals">
              {t('calc.decimals')}
            </HelpLabel>
            <input id={`calc-dec-${c.id}`} type="number" min={0} max={6} className="input w-full" value={c.decimals ?? ''} onChange={(e) => patch(i, { decimals: e.target.value === '' ? undefined : Math.min(6, Math.max(0, Math.floor(Number(e.target.value)))) })} />
          </div>
          <div>
            <HelpLabel htmlFor={`calc-unit-${c.id}`} help="bidash.calcUnit">
              {t('calc.unit')}
            </HelpLabel>
            <Select
              id={`calc-unit-${c.id}`}
              value={c.unit ?? 'other'}
              onChange={(v) => patch(i, { unit: v as CalcUnit })}
              options={UNITS.map((u) => ({ value: u, label: t(`calc.units.${u}`) }))}
            />
          </div>
          <div className="flex items-end">
            <button type="button" className="btn-secondary" aria-label={`${t('calc.remove')}: ${c.label || c.id}`} onClick={() => onChange(calcs.filter((_, k) => k !== i))}>
              <Trash2 className="h-4 w-4" aria-hidden />
            </button>
          </div>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          className="btn-secondary"
          disabled={calcs.length >= max}
          onClick={() => onChange([...calcs, { id: slugId('calc', calcs.map((c) => c.id)), label: '', formula: '', unit: 'other' }])}
        >
          {t('calc.add')}
        </button>
        <span className="text-xs text-ink-500">{t('calc.limit', { used: calcs.length, max })}</span>
      </div>
    </div>
  );
}

export function ThemePicker({
  theme,
  schema,
  locale,
  onChange,
}: {
  theme: DashboardTheme | undefined;
  schema?: Pick<DashboardSchema, 'themes'> | null;
  locale: string;
  onChange: (next: DashboardTheme | undefined) => void;
}) {
  const { t } = useTranslation('dashboardsDepth');
  const themes = schema?.themes?.length ? schema.themes : FALLBACK_THEMES;
  const palette = theme?.palette ?? 'default';
  const lang = locale.startsWith('es') ? 'es' : 'en';
  const set = (next: DashboardTheme) => onChange(next.palette === 'default' && !next.accent ? undefined : next);
  return (
    <fieldset className="space-y-2">
      <legend className="flex items-center gap-1 text-sm font-medium">
        {t('theme.title')}
        <HelpTip id="bidash.theme" />
      </legend>
      <div role="radiogroup" aria-label={t('theme.title')} className="flex flex-wrap gap-2">
        {themes.map((p) => {
          const cols = themeColors({ palette: p.id, accent: palette === p.id ? theme?.accent : undefined }, { themes });
          const on = p.id === palette;
          return (
            <button
              key={p.id}
              type="button"
              role="radio"
              aria-checked={on}
              onClick={() => set({ palette: p.id, ...(theme?.accent ? { accent: theme.accent } : {}) })}
              className={`rounded-lg border px-2 py-1.5 text-left text-xs ${on ? 'border-accent-500 ring-1 ring-accent-500' : 'border-ink-200 dark:border-ink-700'}`}
            >
              <span className="mb-1 flex gap-0.5" aria-hidden="true">
                {cols.slice(0, 6).map((c, i) => (
                  <span key={i} className="inline-block h-3 w-3 rounded-sm" style={{ background: c }} />
                ))}
              </span>
              <span className="font-medium">{p.label[lang]}</span>
            </button>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <HelpLabel htmlFor="theme-accent" help="bidash.themeAccent">
          {t('theme.accent')}
        </HelpLabel>
        <input
          id="theme-accent"
          type="color"
          className="h-8 w-12 cursor-pointer rounded border border-ink-300 dark:border-ink-600"
          value={theme?.accent ?? themeColors({ palette }, { themes })[0] ?? '#2563eb'}
          onChange={(e) => set({ palette, accent: e.target.value.toLowerCase() })}
        />
        {theme?.accent ? (
          <button type="button" className="btn-secondary" onClick={() => set({ palette })}>
            {t('theme.clearAccent')}
          </button>
        ) : null}
      </div>
    </fieldset>
  );
}
