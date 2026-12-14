/**
 * One computed dashboard panel: a header (title, stale-data badge, comments), the body by kind (see `charts/`),
 * and the actions of a clicked mark (filter the others, drill, add a note).
 */
import { useMemo, useState } from 'react';
import { MessageSquare } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { DashboardSchema, DashboardTheme, PanelClick, PanelResult, Tone } from '@/api/dashboardTypes';
import { localizeCode } from '@/api/errors';
import { PanelBody } from '@/components/dashboards/charts/PanelBody';
import type { ChartCtx, MarkInfo } from '@/components/dashboards/charts/ctx';
import { formatValue } from '@/components/dashboards/dashboards.helpers';
import {
  ANNOTATABLE,
  TONES,
  isPicked,
  isStale,
  themeColors,
  tonesOf,
  toneColor,
  type CrossMap,
} from '@/components/dashboards/depth.helpers';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';

/** Panel error `{code, params}` as one translated sentence (the code itself when this build has no text). */
function errorSentence(p: PanelResult): string {
  return localizeCode(p.error?.code, p.error?.params, p.error?.code) ?? '';
}

export interface PanelNote {
  id: string;
  x: string | null;
  body: string;
}

export interface PanelActions {
  /** Click on a mark of a `cross_filter` panel. */
  onCross?: (panel: PanelResult, click: PanelClick, value: string) => void;
  /** Click on a mark of a `drill` panel. */
  onDrill?: (panel: PanelResult, click: PanelClick, value: string) => void;
  /** "Add note here" on a mark (the person may comment). */
  onNote?: (panelId: string, x: string) => void;
  /** Open the comments of this panel. */
  onComments?: (panelId: string) => void;
}

export interface PanelViewProps {
  panel: PanelResult;
  locale: string;
  theme?: DashboardTheme | null;
  schema?: DashboardSchema | null;
  cross?: CrossMap;
  actions?: PanelActions;
  /** Notes and comments of this panel (`anchor` `panel:<id>[@x]`). */
  notes?: PanelNote[];
  commentCount?: number;
}

export function PanelView({ panel, locale, theme, schema, cross, actions, notes = [], commentCount = 0 }: PanelViewProps) {
  const { t } = useTranslation('dashboards');
  const { t: td } = useTranslation('dashboardsDepth');
  const [selected, setSelected] = useState<MarkInfo | null>(null);
  const click = panel.click;
  const colors = useMemo(() => themeColors(theme, schema), [theme, schema]);
  const tones = useMemo(() => Object.fromEntries(TONES.map((k) => [k, toneColor(k, schema)])) as Record<Tone, string>, [schema]);
  const canNote = !!actions?.onNote && ANNOTATABLE.includes(panel.kind);

  // A click does what the panel is set to do (filter the others, drill). On a line, area or bar a writer can also
  // pin a note to the mark: that is offered right after, and is the only action when the panel has no click behaviour.
  const primary = click?.action === 'cross_filter' && actions?.onCross ? 'cross' : click?.action === 'drill' && actions?.onDrill ? 'drill' : null;
  const onMark = (m: MarkInfo) => {
    if (primary === 'cross' && click) actions?.onCross?.(panel, click, m.label);
    else if (primary === 'drill' && click) actions?.onDrill?.(panel, click, m.label);
    if (!canNote) return;
    if (primary) setSelected((cur) => (cur?.label === m.label ? null : m));
    else actions?.onNote?.(panel.id, m.label);
  };
  const noted = useMemo(() => new Set(notes.flatMap((n) => (n.x ? [n.x] : []))), [notes]);

  const ctx: ChartCtx = {
    colors,
    tones,
    locale,
    fmt: (v) => formatValue(v, panel.unit, panel.currency, locale),
    onMark: primary || canNote ? onMark : undefined,
    picked: (label) => isPicked(cross, click, label),
    noted,
    toneWord: (k) => td(`tones.${k}`),
    noRows: t('noRows'),
  };

  const stale = !panel.error && isStale(panel.freshness);
  const asOf = panel.freshness ? formatDateTime(panel.freshness.as_of) : '';
  const present = tonesOf(panel);

  return (
    <section
      aria-label={panel.title || undefined}
      data-panel={panel.id}
      title={!panel.error && panel.freshness ? td('freshness.asOf', { time: asOf }) : undefined}
      className="min-w-0 rounded-xl border border-ink-200 bg-white p-4 dark:border-ink-700 dark:bg-ink-900"
    >
      <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
        {panel.title ? <h3 className="text-sm font-medium text-ink-500 dark:text-ink-400">{panel.title}</h3> : <span />}
        <span className="flex flex-wrap items-center gap-1.5">
          {stale ? (
            <span role="status" className="rounded-full bg-warn-50 px-2 py-0.5 text-xs font-medium text-warn-700 dark:bg-warn-500/15 dark:text-warn-400">
              {panel.freshness?.refresh_failed ? td('freshness.refreshFailed', { time: asOf }) : td('freshness.stale', { time: asOf })}
            </span>
          ) : null}
          {stale ? <HelpTip id="bidash.stale" /> : null}
          {actions?.onComments && panel.kind !== 'text' ? (
            <button
              type="button"
              className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"
              aria-label={td('comments.panelAria', { title: panel.title || panel.id, count: commentCount })}
              onClick={() => actions.onComments?.(panel.id)}
            >
              <MessageSquare className="h-3.5 w-3.5" aria-hidden />
              {commentCount > 0 ? <span data-testid="comment-badge">{commentCount}</span> : null}
            </button>
          ) : null}
        </span>
      </div>

      {panel.error ? (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          <span className="block font-medium">{t('panelFailed')}</span>
          <span className="block text-ink-600 dark:text-ink-300">{errorSentence(panel)}</span>
        </p>
      ) : (
        <PanelBody p={panel} ctx={ctx} />
      )}

      {!panel.error && present.length > 0 && panel.kind !== 'text' ? (
        <p className="mt-2 flex flex-wrap gap-x-3 text-xs text-ink-500">
          {present.map((k) => (
            <span key={k} className="inline-flex items-center gap-1">
              <span className="inline-block h-2 w-2 rounded-full" style={{ background: tones[k] }} aria-hidden="true" />
              {td(`tones.${k}`)}
            </span>
          ))}
        </p>
      ) : null}

      {selected ? (
        <div role="group" aria-label={td('marks.actionsFor', { label: selected.label })} className="mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-ink-50 p-2 text-sm dark:bg-ink-800">
          <span className="font-medium">{selected.label}</span>
          <span className="inline-flex items-center gap-1">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                actions?.onNote?.(panel.id, selected.label);
                setSelected(null);
              }}
            >
              {td('marks.addNote')}
            </button>
            <HelpTip id="bidash.annotation" />
          </span>
          <button type="button" className="btn-secondary" onClick={() => setSelected(null)}>
            {td('marks.close')}
          </button>
        </div>
      ) : null}

      {notes.some((n) => n.x) ? (
        <ul aria-label={td('marks.notes')} className="mt-2 space-y-0.5 text-xs text-ink-600 dark:text-ink-300">
          {notes
            .filter((n) => n.x)
            .map((n) => (
              <li key={n.id}>
                <span aria-hidden="true">▲ </span>
                <span className="font-medium">{n.x}</span>: {n.body.slice(0, 140)}
              </li>
            ))}
        </ul>
      ) : null}

      {!panel.error && panel.skipped_filters?.length ? (
        <p className="mt-2 text-xs text-ink-500">{t('skipped', { filters: panel.skipped_filters.join(', ') })}</p>
      ) : null}
      {!panel.error && panel.metric ? (
        <p className="mt-1 text-xs text-ink-400">{t('metricUsed', { name: panel.metric.name, version: panel.metric.version })}</p>
      ) : null}
      {!panel.error && panel.semantic_model ? (
        <p className="mt-1 text-xs text-ink-400">{td('semanticUsed', { name: panel.semantic_model.name, version: panel.semantic_model.version })}</p>
      ) : null}
      {!panel.error && panel.truncated_input ? <p className="mt-1 text-xs text-ink-400">{t('truncated')}</p> : null}
    </section>
  );
}
