import type { AnalysisKind, AnalysisResult } from '@/api/types';
import { formatFixed, formatInteger, formatNumber } from '@/i18n/format';

/** Data-source kinds the analyses API can read into a table (it has a driver for each). */
export const TABULAR_SOURCE_KINDS: readonly string[] = [
  'csv_upload',
  'excel_upload',
  'parquet_upload',
  'derived',
  'postgres',
  'redshift',
  'mysql',
  'sqlserver',
  'oracle',
  'snowflake',
  'bigquery',
];

export type ParamLabel =
  | 'groupingColumn'
  | 'measureColumn'
  | 'columnA'
  | 'columnB'
  | 'responseColumn'
  | 'predictors'
  | 'timeColumn'
  | 'eventColumn'
  | 'groupColumnOptional'
  | 'groupColumn'
  | 'covariates'
  | 'seriesColumn'
  | 'order'
  | 'horizon'
  | 'dateColumn'
  | 'valueColumn'
  | 'horizonDays';

export type FieldType = 'column' | 'columns' | 'order' | 'int';
export type FieldValue = string | string[];

export interface ParamField {
  name: string;
  label: ParamLabel;
  type: FieldType;
  required: boolean;
  placeholder?: string;
}

const col = (name: string, label: ParamLabel, required = true): ParamField => ({
  name,
  label,
  type: 'column',
  required,
});

const GROUP_MEASURE = [col('grouping_column', 'groupingColumn'), col('measure_column', 'measureColumn')];

export const KIND_PARAM_FIELDS: Record<AnalysisKind, ParamField[]> = {
  ttest: GROUP_MEASURE,
  welch_ttest: GROUP_MEASURE,
  paired_ttest: [col('column_a', 'columnA'), col('column_b', 'columnB')],
  mannwhitney: GROUP_MEASURE,
  anova_oneway: GROUP_MEASURE,
  kruskal: GROUP_MEASURE,
  chi2: [col('column_a', 'columnA'), col('column_b', 'columnB')],
  ols: [
    col('response', 'responseColumn'),
    { name: 'predictors', label: 'predictors', type: 'columns', required: true },
  ],
  kaplan_meier: [
    col('time_column', 'timeColumn'),
    col('event_column', 'eventColumn'),
    col('group_column', 'groupColumnOptional', false),
  ],
  logrank: [
    col('time_column', 'timeColumn'),
    col('event_column', 'eventColumn'),
    col('group_column', 'groupColumn'),
  ],
  cox_ph: [
    col('time_column', 'timeColumn'),
    col('event_column', 'eventColumn'),
    { name: 'covariates', label: 'covariates', type: 'columns', required: true },
  ],
  arima: [
    col('column', 'seriesColumn'),
    { name: 'order', label: 'order', type: 'order', required: false, placeholder: '1,1,1' },
    { name: 'horizon', label: 'horizon', type: 'int', required: false, placeholder: '10' },
  ],
  prophet: [
    col('date_column', 'dateColumn'),
    col('value_column', 'valueColumn'),
    { name: 'horizon_days', label: 'horizonDays', type: 'int', required: false, placeholder: '30' },
  ],
};

const ORDER_RE = /^\s*\d+\s*,\s*\d+\s*,\s*\d+\s*$/;
const INT_RE = /^\s*[1-9]\d*\s*$/;

function isEmpty(v: FieldValue | undefined): boolean {
  return v === undefined || (Array.isArray(v) ? v.length === 0 : v.trim() === '');
}

/** Fields the user still has to complete: required and empty, or filled but malformed. */
export function fieldsToFix(fields: ParamField[], values: Record<string, FieldValue>): ParamField[] {
  return fields.filter((f) => {
    const v = values[f.name];
    if (isEmpty(v)) return f.required;
    if (f.type === 'order') return !ORDER_RE.test(v as string);
    if (f.type === 'int') return !INT_RE.test(v as string);
    return false;
  });
}

/** The request `params`: empty optional fields are left out, never sent as ''. */
export function buildParams(
  fields: ParamField[],
  values: Record<string, FieldValue>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const f of fields) {
    const v = values[f.name];
    if (isEmpty(v)) continue;
    if (f.type === 'columns') out[f.name] = v as string[];
    else if (f.type === 'order') out[f.name] = (v as string).split(',').map((s) => parseInt(s.trim(), 10));
    else if (f.type === 'int') out[f.name] = parseInt(v as string, 10);
    else out[f.name] = (v as string).trim();
  }
  return out;
}

export type Translate = (key: string, opts?: Record<string, unknown>) => string;

const INTEGER_PARAMS = new Set(['dof', 'horizon']);

/** p-values and other tiny numbers: `1.23E-5` in the interface locale. */
export function formatScientific(v: number): string {
  return formatNumber(v, { notation: 'scientific', maximumFractionDigits: 2 });
}

function formatParam(key: string, v: number | string): string {
  if (typeof v !== 'number') return String(v);
  if (key === 'p') return v < 0.001 ? formatScientific(v) : formatFixed(v, 4);
  if (INTEGER_PARAMS.has(key)) return formatInteger(v);
  return formatNumber(v, { maximumSignificantDigits: 4 });
}

/**
 * The interpretation sentence in the interface language. Results from before
 * the server sent `interpretation_code`, or with a code this build does not
 * know, fall back to the server's English prose.
 */
export function analysisInterpretation(
  result: AnalysisResult,
  t: Translate,
  exists: (key: string) => boolean,
): string {
  const code = result.interpretation_code;
  if (!code || !exists(`analyses.interpretation.${code}`)) return result.interpretation;
  const raw = result.interpretation_params ?? {};
  const params: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(raw)) params[k] = formatParam(k, v);
  const verdict = typeof raw.verdict === 'string' ? raw.verdict : 'na';
  params.verdict = t(`analyses.interpretation.verdict.${verdict}`, params);
  return t(`analyses.interpretation.${code}`, params);
}
