/** The freshness badge: how long ago the data was brought up to date, against its limit. */
import { formatNumber } from '@/i18n/format';
import { statusPill, useT } from './common';

export interface FreshnessValue {
  status: string;
  age_hours: number | null;
  sla_hours: number | null;
}

export function FreshnessPill({ value }: { value: FreshnessValue | null | undefined }) {
  const tt = useT();
  if (!value) return <span className="text-ink-400">—</span>;
  const label = tt(`freshness.${value.status}`);
  const age = value.age_hours == null ? null : tt('freshness.age', { hours: formatNumber(value.age_hours, { maximumFractionDigits: 1 }) });
  const sla = value.sla_hours == null ? '' : ` / ${tt('freshness.limit', { hours: formatNumber(value.sla_hours) })}`;
  return (
    <span className={statusPill(value.status === 'no_sla' ? 'unchanged' : value.status)} title={age ? `${age}${sla}` : undefined}>
      {label}
    </span>
  );
}
