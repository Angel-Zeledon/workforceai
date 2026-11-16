import { lazy, Suspense, type ComponentProps } from 'react';
import type PlotType from 'react-plotly.js';

/**
 * Drop-in for `react-plotly.js`'s `<Plot>` that loads Plotly (~1 MB gzip) on
 * first render instead of with the page bundle, so pages without charts
 * never download it. Import this, never `react-plotly.js` directly.
 */
const Plot = lazy(() => import('react-plotly.js'));

export function LazyPlot(props: ComponentProps<typeof PlotType>) {
  const { style } = props;
  return (
    <Suspense
      fallback={
        <div
          aria-hidden
          className="animate-pulse rounded-lg bg-ink-100 motion-reduce:animate-none dark:bg-ink-800"
          style={{ width: '100%', minHeight: 120, ...style }}
        />
      }
    >
      <Plot {...props} />
    </Suspense>
  );
}
