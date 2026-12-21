/**
 * Generic Plotly chart wrapper.
 *
 * The API returns Plotly figures as JSON; this component renders one.
 * Features:
 * - Skeleton loader while the upstream query is in flight.
 * - Error card with a retry hook when the request fails.
 * - "Empty" placeholder when no data is yet available.
 * - Responsive sizing — fills the parent's width and uses the figure's
 *   native height (or a fallback).
 *
 * - Text alternative (WCAG 1.1.1): the chart is a named `role="figure"`
 *   with a screen-reader summary computed from the traces, plus a
 *   "View as table" toggle (see ChartTextAlternative).
 * - Theme-aware: in dark mode the API figure's paper, fonts, title and
 *   grid are re-coloured with `usePlotlyTheme` (Plotly ignores Tailwind's
 *   `dark` class, and API figures ship light-theme colours).
 *
 * Plot data shape comes from the API's PlotEnvelope (figure.data +
 * figure.layout). Pass `loading` / `error` from a TanStack Query
 * useQuery call.
 */

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { LazyPlot as Plot } from '@/components/LazyPlot';
import { useTranslation } from 'react-i18next';

import { errorMessage } from '@/api/errors';
import type { PlotlyFigure as PlotlyFigureData } from '../api/types';
import { usePlotlyTheme } from '@/hooks/usePlotlyTheme';
import { ChartTextAlternative } from './ChartTextAlternative';
import { titleText } from './chartSummary';
import { themeFigureLayout } from './plotlyLayout';

export interface PlotlyFigureProps {
  /** The Plotly figure JSON returned by the API. */
  figure?: PlotlyFigureData | null;
  /** True while the upstream query is in flight. */
  loading?: boolean;
  /** Set when the upstream query failed. */
  error?: Error | null | undefined;
  /** Retry callback wired to the upstream query's `refetch`. */
  onRetry?: () => void;
  /** Optional title shown above the chart (overrides figure.layout.title). */
  title?: string;
  /** A "?" tip shown right after the title. */
  titleHelp?: ReactNode;
  /** Description / caption shown beneath the title. */
  caption?: string;
  /** Pinned height in px; auto when omitted. */
  height?: number;
  /** Optional className passed to the outer card. */
  className?: string;
  /** Hide the toolbar / mode-bar. */
  hideToolbar?: boolean;
  /**
   * Accessible name when there is no visible `title` and the figure has no
   * layout title of its own.
   */
  ariaLabel?: string;
  /** Screen-reader summary; computed from the figure data when omitted. */
  summary?: string;
  /**
   * Offer the "View as table" toggle (default true). Turn it off when the
   * page already shows the same numbers in a table next to the chart.
   */
  showDataTable?: boolean;
}


const skeletonStyle: React.CSSProperties = {
  background:
    'linear-gradient(110deg, rgba(91,141,239,0.06), rgba(91,141,239,0.12), rgba(91,141,239,0.06))',
  backgroundSize: '200% 100%',
  animation: 'pcShimmer 1.4s linear infinite',
  borderRadius: 12,
};

export function PlotlyFigure({
  figure,
  loading = false,
  error,
  onRetry,
  title,
  titleHelp,
  caption,
  height,
  className,
  hideToolbar = false,
  ariaLabel,
  summary,
  showDataTable = true,
}: PlotlyFigureProps) {
  const { t } = useTranslation('runs');
  // Plotly does not read Tailwind's `dark` class: pick zinc tones per theme.
  const plot = usePlotlyTheme();
  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState<number>(640);

  useEffect(() => {
    if (!containerRef.current) return;
    const el = containerRef.current;
    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        setWidth(Math.max(280, Math.floor(entry.contentRect.width)));
      }
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const layout = useMemo(() => {
    if (!figure) return undefined;
    const layoutCopy = { ...(figure.layout || {}) };
    if (title) {
      layoutCopy.title = { text: title };
    }
    layoutCopy.autosize = true;
    return themeFigureLayout(layoutCopy, plot);
  }, [figure, title, plot]);

  const config: Partial<Plotly.Config> = useMemo(
    () => ({
      displayModeBar: !hideToolbar,
      displaylogo: false,
      modeBarButtonsToRemove: [
        'lasso2d',
        'select2d',
        'autoScale2d',
        'toggleSpikelines',
      ] as Plotly.ModeBarDefaultButtons[],
      responsive: true,
    }),
    [hideToolbar],
  );

  const inferredHeight =
    height ??
    (figure?.layout && typeof figure.layout.height === 'number'
      ? (figure.layout.height as number)
      : 380);

  return (
    <div ref={containerRef} className={['card', className ?? ''].join(' ')} data-testid="plotly-figure">
      {(title || caption) && (
        <div style={{ marginBottom: 8 }}>
          {title && (
            <div style={{ fontWeight: 600, fontSize: 14, color: plot.strongColor, display: 'flex', alignItems: 'center', gap: 4 }}>
              {title}
              {titleHelp}
            </div>
          )}
          {caption && (
            <div style={{ fontSize: 12, color: plot.fontColor, marginTop: 2 }}>{caption}</div>
          )}
        </div>
      )}

      {loading && (
        <div
          aria-busy
          aria-live="polite"
          style={{ ...skeletonStyle, width: '100%', height: inferredHeight }}
        />
      )}

      {!loading && error && (
        <div
          role="alert"
          className="text-danger-700 dark:text-danger-300"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            padding: 16,
            border: '1px solid rgba(239, 68, 68, 0.25)',
            background: 'rgba(239, 68, 68, 0.08)',
            borderRadius: 12,
            fontSize: 13,
          }}
        >
          <div>
            <div style={{ fontWeight: 600 }}>{t('plot.renderError')}</div>
            <div style={{ marginTop: 2 }}>{errorMessage(error) || t('plot.unknownError')}</div>
          </div>
          {onRetry && (
            <button className="btn-secondary" onClick={onRetry}>
              {t('actions.retry', { ns: 'common' })}
            </button>
          )}
        </div>
      )}

      {!loading && !error && figure && layout && (
        <ChartTextAlternative
          data={figure.data}
          layout={layout}
          title={title || titleText(layout.title) || ariaLabel}
          summary={summary}
          showTable={showDataTable}
        >
          <Plot
            data={figure.data as Plotly.Data[]}
            layout={{ ...layout, width, height: inferredHeight } as Partial<Plotly.Layout>}
            config={config}
            useResizeHandler
            style={{ width: '100%', height: inferredHeight }}
          />
        </ChartTextAlternative>
      )}

      {!loading && !error && !figure && (
        <div
          className="text-ink-500 dark:text-ink-400"
          style={{
            width: '100%',
            height: inferredHeight,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: 13,
            border: '1px dashed rgba(148, 163, 184, 0.4)',
            borderRadius: 12,
          }}
        >
          {t('plot.empty')}
        </div>
      )}

      <style>{`
        @keyframes pcShimmer {
          0% { background-position: 200% 0; }
          100% { background-position: -200% 0; }
        }
      `}</style>
    </div>
  );
}
