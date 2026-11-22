/**
 * /workspaces/:wsId/monitoring — legacy URL, kept renderable (N2 redirects it
 * to Deployments > Health). The body lives in `MonitoringBody`.
 */

import { useParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { MonitoringBody } from '@/components/monitoring/MonitoringBody';
import { PageHeader } from '@/components/ui/PageHeader';

export function Monitoring() {
  const { t } = useTranslation('monitoring');
  const { wsId = '' } = useParams<{ wsId: string }>();
  return (
    <div className="space-y-5">
      <PageHeader title={t('rules.title')} meta={<span>{t('rules.subtitle')}</span>} />
      <MonitoringBody wsId={wsId} />
    </div>
  );
}
