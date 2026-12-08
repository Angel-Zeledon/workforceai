import type { CalendarCountry, FoldStrategy, ForecastSettings, GapFill } from '@/api/types';

/** Mirrors services/api/pycaret_server/api/model_selection.py. */
export const DEFAULT_FH = 12;
export const DEFAULT_FORECAST_FOLDS = 3;
export const DEFAULT_FOLD_STRATEGY: FoldStrategy = 'expanding';
export const FH_RANGE = { min: 1, max: 500 } as const;
export const FORECAST_FOLDS_RANGE = { min: 2, max: 10 } as const;

type OptionalForecast =
  | 'date_column'
  | 'duplicates'
  | 'bad_dates'
  | 'drop_text_target'
  | 'gap_fill'
  | 'calendar'
  | 'series_column';
export type ResolvedForecast = Required<Omit<ForecastSettings, OptionalForecast>> &
  Pick<ForecastSettings, OptionalForecast>;

/** Stored settings with the server defaults filled in (`date_column` stays optional). */
export function resolveForecast(f: ForecastSettings | undefined): ResolvedForecast {
  return {
    fh: f?.fh ?? DEFAULT_FH,
    fold: f?.fold ?? DEFAULT_FORECAST_FOLDS,
    fold_strategy: f?.fold_strategy ?? DEFAULT_FOLD_STRATEGY,
    ...(f?.date_column ? { date_column: f.date_column } : {}),
    ...(f?.duplicates ? { duplicates: f.duplicates } : {}),
    ...(f?.bad_dates ? { bad_dates: f.bad_dates } : {}),
    ...(f?.drop_text_target ? { drop_text_target: true } : {}),
    ...(f?.gap_fill ? { gap_fill: f.gap_fill } : {}),
    ...(f?.calendar ? { calendar: f.calendar } : {}),
    ...(f?.series_column ? { series_column: f.series_column } : {}),
  };
}

/** Countries with a holiday calendar (mirrors the server). */
export const CALENDAR_COUNTRIES: CalendarCountry[] = ['AR', 'CL', 'CO', 'CR', 'ES', 'MX', 'PE', 'US'];

// Mirrors services/api/pycaret_server/runs/time_series.py (`default_gap_fill`).
const FLOW_WORDS = new Set([
  'sales', 'sale', 'sold', 'units', 'unit', 'qty', 'quantity', 'orders', 'order', 'revenue',
  'turnover', 'demand', 'transactions', 'tickets', 'visits', 'bookings', 'ventas', 'venta',
  'vendido', 'vendidos', 'vendidas', 'unidades', 'cantidad', 'pedidos', 'importe', 'ingresos',
  'facturacion', 'demanda', 'transacciones', 'reservas', 'visitas', 'consumo', 'llamadas', 'calls',
]);
const LEVEL_WORDS = new Set([
  'stock', 'inventory', 'level', 'price', 'balance', 'temperature', 'rate', 'existencias',
  'inventario', 'nivel', 'precio', 'saldo', 'temperatura', 'tasa', 'cotizacion', 'tipo',
  'ocupacion', 'occupancy',
]);

/** The gap rule the server picks when none is set: zero for flows (sales,
 *  units), estimates for levels (stock, price) and anything else. */
export function defaultGapFill(target: string | null | undefined): GapFill {
  const words = (target ?? '')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
  if (words.some((w) => LEVEL_WORDS.has(w))) return 'interpolate';
  if (words.some((w) => FLOW_WORDS.has(w))) return 'zero';
  return 'interpolate';
}

/** Fewest rows the series needs: the holdout and each fold take `fh` points,
 *  and at least one point must remain to train the first fold. */
export function minRowsForForecast(f: ResolvedForecast): number {
  return (f.fold + 1) * f.fh + 1;
}

/** `experiments` catalogue key of the "no date column" notice. */
export const NO_DATE_NOTICE_KEY = 'forecast.noDateNotice';

/**
 * English text of the notice, still read by `pages/RunResults.tsx` (group C).
 * @deprecated Translate `NO_DATE_NOTICE_KEY` with `useTranslation('experiments')` instead.
 */
export const NO_DATE_NOTICE = 'No date column: rows are treated as already in time order.';

const DATE_PUNCTUATION = /[-/:]/;

/** Profile columns that look like dates, mirroring the server's narrow rule
 *  (a datetime column, or text whose every sampled value has a digit, date
 *  punctuation and parses as a date). The server decides; this only guides
 *  the picker and the notices. */
export function likelyDateColumns(
  columns: { name: string; kind: string; sample_values?: unknown[] }[],
  target: string | null,
): string[] {
  return columns
    .filter((c) => c.name !== target)
    .filter((c) => {
      if (c.kind === 'datetime') return true;
      if (c.kind !== 'categorical' && c.kind !== 'text') return false;
      const values = (c.sample_values ?? []).filter((v) => v != null);
      return (
        values.length > 0 &&
        values.every(
          (v) =>
            typeof v === 'string' &&
            /\d/.test(v) &&
            DATE_PUNCTUATION.test(v) &&
            !Number.isNaN(Date.parse(v)),
        )
      );
    })
    .map((c) => c.name);
}
