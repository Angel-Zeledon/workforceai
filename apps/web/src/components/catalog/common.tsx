/** Small shared pieces of the catalog UI: badges, a term pill, the member picker. */
import type { Certification, FreshnessInfo, SensitivityClass } from '@/api/catalog';
import { certPill, freshPill, scorePill, sensPill, useC } from './helpers';

import { ErrorLine, Field, Section } from '@/components/transforms/common';

// eslint-disable-next-line react-refresh/only-export-components -- shared constant re-exported with the pieces
export { inputCls } from '@/components/transforms/common';
export { ErrorLine, Field, Section };

export function CertBadge({ value }: { value: Certification }) {
  const c = useC();
  return <span className={certPill(value)}>{c(`cert.${value}`)}</span>;
}

export function SensitivityBadge({ value }: { value: SensitivityClass | null }) {
  const c = useC();
  if (!value) return null;
  return <span className={sensPill(value)}>{c(`sens.${value}`)}</span>;
}

export function FreshnessBadge({ value }: { value: FreshnessInfo | null | undefined }) {
  const c = useC();
  if (!value || value.status === 'unknown') return null;
  const title = value.age_hours == null ? undefined : c('fresh.age', { hours: Math.round(value.age_hours * 10) / 10 });
  return (
    <span className={freshPill(value.status)} title={title}>
      {c(`fresh.${value.status}`)}
    </span>
  );
}

export function ScoreBadge({ score }: { score: number }) {
  const c = useC();
  return (
    <span className={scorePill(score)} title={c('trust.scoreHint')}>
      {c('trust.score', { score })}
    </span>
  );
}
