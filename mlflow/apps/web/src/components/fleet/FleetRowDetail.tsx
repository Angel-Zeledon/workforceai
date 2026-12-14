/** The expanded row of the fleet table: budget numbers, runbooks, breach workflows, embedding drift. */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import type { FleetRow } from '@/api/fleet';
import { Button } from '@/components/ui/Button';
import { EmbeddingDriftCard } from './EmbeddingDriftCard';
import { RunbooksPanel } from './RunbooksPanel';
import { WorkflowsCard } from './WorkflowsCard';
import { HINT } from './fleetUi';

export function FleetRowDetail({ wsId, row: r, canWrite }: { wsId: string; row: FleetRow; canWrite: boolean }) {
  const { t } = useTranslation('deploy');
  const [drift, setDrift] = useState(false);
  const b = r.budget;
  return (
    <div className="space-y-4" data-testid={`fleet-detail-${r.slug}`}>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-[13px] sm:grid-cols-4">
        <Fact k={t('fleet.detail.errors')} v={`${b.errors} / ${b.requests}`} />
        <Fact k={t('fleet.detail.allowed')} v={b.allowed_errors == null ? '-' : String(Math.round(b.allowed_errors))} />
        <Fact k={t('fleet.detail.burn1h')} v={b.burn_1h == null ? '-' : `${b.burn_1h}x`} />
        <Fact k={t('fleet.detail.burn6h')} v={b.burn_6h == null ? '-' : `${b.burn_6h}x`} />
        <Fact k={t('fleet.detail.runtime')} v={r.runtime ? `${r.runtime.name} (${r.runtime.status ?? '-'})` : t('fleet.mode.in_process')} />
        <Fact k={t('fleet.detail.rollout')} v={r.rollout_active ? t('fleet.detail.rolloutOn') : '-'} />
        <Fact k={t('fleet.detail.latestAlert')} v={r.alerts.latest?.name ?? '-'} />
        <Fact k={t('fleet.detail.owner')} v={r.owner?.email ?? '-'} />
      </dl>
      <div className="flex flex-wrap gap-2">
        <Link to={`/deployments/${r.id}`} className="btn-secondary">
          {t('fleet.detail.open')}
        </Link>
        <Button onClick={() => setDrift(!drift)} aria-expanded={drift}>
          {drift ? t('fleet.detail.hideDrift') : t('fleet.detail.showDrift')}
        </Button>
        {r.runtime?.on_pool && <span className={HINT}>{t('fleet.detail.podsHint')}</span>}
      </div>
      {drift && <EmbeddingDriftCard deploymentId={r.id} />}
      <WorkflowsCard wsId={wsId} deploymentId={r.id} canWrite={canWrite} />
      <RunbooksPanel wsId={wsId} canWrite={canWrite} deploymentId={r.id} />
    </div>
  );
}

function Fact({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <dt className="text-[11.5px] text-ink-500">{k}</dt>
      <dd className="font-mono text-ink-900 dark:text-ink-50">{v}</dd>
    </div>
  );
}
