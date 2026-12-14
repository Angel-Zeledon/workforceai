import {
  lazy,
  Suspense,
  useEffect,
  useMemo,
  useState,
  type ComponentProps,
} from "react";
import type PlotType from "react-plotly.js";
import { useTranslation } from "react-i18next";
import { currentLanguage } from "@/i18n";

/**
 * Drop-in for `react-plotly.js`'s `<Plot>` that loads Plotly (~1 MB gzip) on
 * first render instead of with the page bundle, so pages without charts
 * never download it. Import this, never `react-plotly.js` directly.
 *
 * In Spanish it also hands Plotly its `es` locale (modebar tooltips, hover
 * labels, month and day names), loaded as a small separate chunk only then.
 */
const Plot = lazy(() => import("react-plotly.js"));

type PlotlyLocale = (typeof import("./plotlyLocaleEs"))["plotlyLocaleEs"];

/** Plotly `config` with the interface language applied. */
function useLocalizedPlotConfig(
  config: ComponentProps<typeof PlotType>["config"],
) {
  // Subscribing re-renders on a language switch; the value comes from currentLanguage().
  useTranslation();
  const lang = currentLanguage();
  const [es, setEs] = useState<PlotlyLocale | null>(null);
  useEffect(() => {
    if (lang !== "es" || es) return;
    let cancelled = false;
    void import("./plotlyLocaleEs").then((m) => {
      if (!cancelled) setEs(m.plotlyLocaleEs);
    });
    return () => {
      cancelled = true;
    };
  }, [lang, es]);
  return useMemo(
    () =>
      lang === "es" && es
        ? ({ ...config, locale: "es", locales: { es } } as typeof config)
        : { ...config, locale: "en" },
    [config, lang, es],
  );
}

export function LazyPlot(props: ComponentProps<typeof PlotType>) {
  const { style } = props;
  const config = useLocalizedPlotConfig(props.config);
  return (
    <Suspense
      fallback={
        <div
          aria-hidden
          className="animate-pulse rounded-lg bg-ink-100 motion-reduce:animate-none dark:bg-ink-800"
          style={{ width: "100%", minHeight: 120, ...style }}
        />
      }
    >
      <Plot {...props} config={config} />
    </Suspense>
  );
}
