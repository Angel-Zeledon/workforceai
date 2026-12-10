/** Serving cost of one deployment: this month, last 30 days and total, from the workspace's own prices. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { costsApi, formatMoney } from '@/api/costs';
import { Card } from '@/components/ui/Card';
import { formatDecimal } from '@/i18n/format';

export function DeploymentCostCard({ deploymentId }: { deploymentId: string }) {
  const { t } = useTranslation('settings');
  const q = useQuery({
    queryKey: ['deployment-cost', deploymentId],
    queryFn: () => costsApi.deploymentCost(deploymentId),
    retry: false,
  });
  if (!q.data) return null;
  const c = q.data;
  return (
    <Card header={t('costs.deployment.title')}>
      {!c.priced ? (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('costs.deployment.unpriced')}</p>
      ) : (
        <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div>
            <dt className="text-xs text-ink-500 dark:text-ink-400">{t('costs.deployment.month')}</dt>
            <dd className="font-semibold">{formatMoney(c.this_month, c.currency)}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-500 dark:text-ink-400">{t('costs.deployment.days30')}</dt>
            <dd className="font-semibold">{formatMoney(c.last_30_days, c.currency)}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-500 dark:text-ink-400">{t('costs.deployment.total')}</dt>
            <dd className="font-semibold">{formatMoney(c.total, c.currency)}</dd>
          </div>
          <div>
            <dt className="text-xs text-ink-500 dark:text-ink-400">{t('costs.deployment.hours')}</dt>
            <dd className="font-semibold">{formatDecimal(c.hours, 1)}</dd>
          </div>
        </dl>
      )}
    </Card>
  );
}
