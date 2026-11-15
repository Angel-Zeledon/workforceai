/**
 * Theme helpers for API-supplied Plotly figures. Kept apart from the
 * component so React fast refresh keeps working.
 */

import type { PlotlyTheme } from '@/hooks/usePlotlyTheme';

type LayoutRecord = Record<string, unknown>;

function asRecord(v: unknown): LayoutRecord {
  return v && typeof v === 'object' ? (v as LayoutRecord) : {};
}

/**
 * Re-colour an API figure's layout for the dark card. Light mode is left
 * as the API drew it. Explicit top-level keys beat the figure's template,
 * so this also neutralises a white `plotly` template background.
 */
export function themeFigureLayout(layout: LayoutRecord, theme: PlotlyTheme): LayoutRecord {
  if (!theme.dark) return layout;
  const out: LayoutRecord = {
    ...layout,
    paper_bgcolor: 'rgba(0,0,0,0)',
    plot_bgcolor: 'rgba(0,0,0,0)',
    font: { ...asRecord(layout.font), color: theme.fontColor },
  };
  if (layout.title != null) {
    const title =
      typeof layout.title === 'string' ? { text: layout.title } : asRecord(layout.title);
    out.title = { ...title, font: { ...asRecord(title.font), color: theme.strongColor } };
  }
  const axisKeys = new Set(
    Object.keys(layout).filter((k) => /^[xy]axis\d*$/.test(k)).concat(['xaxis', 'yaxis']),
  );
  for (const key of axisKeys) {
    const axis = asRecord(layout[key]);
    const axisTitle = axis.title;
    out[key] = {
      ...axis,
      gridcolor: theme.gridColor,
      zerolinecolor: theme.gridColor,
      linecolor: theme.gridColor,
      tickfont: { ...asRecord(axis.tickfont), color: theme.fontColor },
      ...(axisTitle != null
        ? {
            title:
              typeof axisTitle === 'string'
                ? { text: axisTitle, font: { color: theme.fontColor } }
                : {
                    ...asRecord(axisTitle),
                    font: { ...asRecord(asRecord(axisTitle).font), color: theme.fontColor },
                  },
          }
        : {}),
    };
  }
  out.legend = {
    ...asRecord(layout.legend),
    bgcolor: 'rgba(0,0,0,0)',
    font: { ...asRecord(asRecord(layout.legend).font), color: theme.fontColor },
  };
  return out;
}
