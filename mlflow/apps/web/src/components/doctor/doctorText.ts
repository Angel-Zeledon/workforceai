/** Words for a data doctor finding, from its `code` + `params` (en/es in `data:doctor.*`). */
import type { TFunction } from 'i18next';
import type { DoctorFinding, DoctorFix } from '@/api/doctor';
import type { HelpId } from '@/components/ui/HelpTip';
import { formatFixed, formatInteger } from '@/i18n/format';

/** The "?" entry that says why each kind of finding matters. */
export const HELP_FOR: Record<string, HelpId> = {
  too_few_rows: 'data.doctorFewRows',
  target_missing_values: 'data.doctorTargetMissing',
  target_constant: 'data.doctorTargetMissing',
  rare_class: 'data.doctorRareClass',
  few_rows_per_class: 'data.doctorRareClass',
  class_imbalance: 'data.doctorImbalance',
  id_like: 'data.doctorId',
  constant_column: 'data.doctorConstant',
  near_constant: 'data.doctorConstant',
  many_nulls: 'data.doctorNulls',
  some_nulls: 'data.doctorNulls',
  duplicate_columns: 'data.doctorDuplicates',
  duplicate_rows: 'data.doctorDuplicates',
  dates_as_text: 'data.doctorDates',
  bad_dates: 'data.doctorDates',
  mixed_date_formats: 'data.doctorDates',
  numbers_as_text: 'data.doctorNumbersText',
  high_cardinality: 'data.doctorCardinality',
  target_leak: 'data.doctorLeak',
  target_leak_suspect: 'data.doctorLeak',
  target_name_derived: 'data.doctorLeak',
  after_outcome: 'data.doctorAfterOutcome',
  after_outcome_suspect: 'data.doctorAfterOutcome',
  date_after_outcome: 'data.doctorAfterOutcome',
  time_drift: 'data.doctorTimeOrder',
  time_ordered: 'data.doctorTimeOrder',
};

const SHOWN_COLUMNS = 3;

/** `a, b, c and 2 more`. */
export function columnList(columns: string[], total: number, t: TFunction<'data'>): string {
  const shown = columns.slice(0, SHOWN_COLUMNS).join(', ');
  const rest = total - Math.min(columns.length, SHOWN_COLUMNS);
  return rest > 0 ? `${shown} ${t('doctor.more', { count: rest })}` : shown;
}

const text = (v: unknown) => (Array.isArray(v) ? v.map(String).join(', ') : v == null ? '' : String(v));
const num = (v: unknown, digits: number) =>
  typeof v === 'number' ? (digits === 0 ? formatInteger(v) : formatFixed(v, digits)) : '';

export function findingText(f: DoctorFinding, reportTarget: string | null, t: TFunction<'data'>): string {
  const p = f.params;
  const key =
    f.code === 'too_few_rows' && f.severity === 'blocker' ? 'too_few_rows_blocker' : f.code;
  return t(`doctor.codes.${key}` as 'doctor.codes.id_like_one', {
    count: f.columns_total || 1,
    cols: columnList(f.columns, f.columns_total, t),
    target: text(p.target) || reportTarget || f.columns[0] || '',
    pct: num(p.pct, 1),
    rows: num(p.rows, 0),
    minimum: num(p.minimum, 0),
    value: text(p.value),
    classes: text(p.classes),
    smallest: num(p.smallest, 0),
    ratio: num(p.ratio, 1),
    majority: text(p.majority),
    minority: text(p.minority),
    defaultValue: f.message,
  });
}

/** Label of a fix button. */
export function fixLabel(fix: DoctorFix, t: TFunction<'data'>): string {
  const p = fix.params;
  const cols = Array.isArray(p.columns) ? p.columns.map(String) : [];
  const list = columnList(cols, cols.length, t);
  const count = cols.length || 1;
  switch (fix.action) {
    case 'drop_columns':
      return t('doctor.fix.drop_columns', { count, cols: list });
    case 'add_step': {
      const type = String(p.type ?? '');
      return t(`doctor.fix.${type}` as 'doctor.fix.imputation', { cols: list, count });
    }
    case 'set_folds':
      return t('doctor.fix.set_folds', { fold: num(p.fold, 0) });
    default:
      return t(`doctor.fix.${fix.action}` as 'doctor.fix.set_class_weight', { cols: list });
  }
}
