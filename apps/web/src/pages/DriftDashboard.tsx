/**
 * Drift Dashboard — `/workspaces/:wsId/drift`. Legacy URL, kept renderable
 * (N2 redirects it to Deployments > Health). The body lives in `DriftBody`.
 */

import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { DriftBody } from '@/components/monitoring/DriftBody';
import { PageHeader } from '@/components/ui/PageHeader';

export function DriftDashboard() {
  const { t } = useTranslation('monitoring');
  const { wsId = '' } = useParams<{ wsId: string }>();
  return (
    <div className="space-y-5">
      <PageHeader title={t('dashboard.title')} meta={<span>{t('dashboard.subtitle')}</span>} />
      <DriftBody wsId={wsId} />
    </div>
  );
}
