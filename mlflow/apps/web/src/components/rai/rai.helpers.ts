import type { CohortCondition, ErrorCohort } from '@/api/rai';
import { formatNumber } from '@/i18n/format';

type Loose = (key: string, options?: Record<string, unknown>) => string;

/** One condition of an error cohort in plain words. */
export function conditionText(c: CohortCondition, t: Loose): string {
  let text: string;
  if (c.op === 'in') {
    const values = c.values.join(', ');
    text = t('errors.cond.in', { feature: c.feature, values: c.more ? `${values} (+${c.more})` : values });
  } else {
    text = t(c.op === 'le' ? 'errors.cond.le' : 'errors.cond.gt', {
      feature: c.feature,
      value: formatNumber(c.value, { maximumSignificantDigits: 4 }),
    });
  }
  return c.missing ? `${text} ${t('errors.cond.missing')}` : text;
}

export function cohortText(c: ErrorCohort, t: Loose): string {
  if (c.conditions.length === 0) return t('errors.allRows');
  return c.conditions.map((x) => conditionText(x, t)).join(` ${t('errors.cond.and')} `);
}

/** Cohorts by error rate, worst first (the server already sends them so; kept for safety). */
export function sortCohorts(cohorts: ErrorCohort[]): ErrorCohort[] {
  return [...cohorts].sort((a, b) => b.error_rate - a.error_rate || b.n - a.n || a.node - b.node);
}
