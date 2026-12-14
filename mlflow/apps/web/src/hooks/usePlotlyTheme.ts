import { resolveTheme, useUIPrefs } from '@/state/uiPrefs';

/**
 * Theme-aware chrome for hand-built Plotly charts.
 *
 * Plotly does not read Tailwind's `dark` class, so each chart has to be
 * handed its colours. Values are the `ink` (zinc) tokens: light uses
 * ink-600 text / ink-800 strong text / ink-200 grid; dark uses ink-400
 * text / ink-200 strong text / ink-700 grid.
 */
export interface PlotlyTheme {
  dark: boolean;
  /** Tick labels, axis titles, legend. */
  fontColor: string;
  /** High-contrast text such as value labels drawn next to bars. */
  strongColor: string;
  /** Grid and zero lines. */
  gridColor: string;
  fontFamily: string;
}

export const PLOTLY_FONT_FAMILY = '"Geist Variable", system-ui, sans-serif';

export function plotlyTheme(dark: boolean): PlotlyTheme {
  return {
    dark,
    fontColor: dark ? '#a1a1aa' : '#52525b',
    strongColor: dark ? '#e4e4e7' : '#27272a',
    gridColor: dark ? '#3f3f46' : '#e4e4e7',
    fontFamily: PLOTLY_FONT_FAMILY,
  };
}

export function usePlotlyTheme(): PlotlyTheme {
  const dark = resolveTheme(useUIPrefs((s) => s.theme)) === 'dark';
  return plotlyTheme(dark);
}

/**
 * Series hues for hand-built charts (Tailwind palette values). Mid-tone, so
 * they read on both the light and the dark card.
 */
export const PLOT_COLORS = {
  /** Main series (sky-400). */
  primary: 'rgb(56, 189, 248)',
  /** Confidence band under the main series (sky-400 at 12%). */
  primaryBand: 'rgba(56, 189, 248, 0.12)',
  /** Reference / running-best overlay (orange-500). */
  reference: 'rgb(249, 115, 22)',
  /** Highlighted bar, e.g. the ensemble row (green-500). */
  highlight: 'rgb(34, 197, 94)',
  /** Comparison bars, e.g. ensemble base models (purple-500). */
  base: 'rgb(168, 85, 247)',
} as const;
