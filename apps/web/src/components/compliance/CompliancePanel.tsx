/**
 * "Compliance" tab of a deployment (EU compliance pack): model card, AI risk
 * self-assessment and record keeping. Documentation support, not legal advice;
 * the banner at the top says so.
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Info } from 'lucide-react';
import { complianceApi } from '@/api/endpoints';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { ModelCardSection } from './ModelCardSection';
import { RecordsSection } from './RecordsSection';
import { RiskSection } from './RiskSection';
import { docLang } from './shared';

export interface CompliancePanelProps {
  deploymentId: string;
}

export function CompliancePanel({ deploymentId }: CompliancePanelProps) {
  const { t, i18n } = useTranslation('deploy');
  const lang = docLang(i18n.language);
  const state = useQuery({
    queryKey: ['compliance', deploymentId, lang],
    queryFn: () => complianceApi.get(deploymentId, lang),
    retry: false,
  });
  if (state.isError) {
    return (
      <RetryErrorCard
        title={t('compliance.loadError')}
        error={state.error}
        onRetry={() => void state.refetch()}
      />
    );
  }
  if (!state.data) return <p className="text-[13px] text-ink-500">…</p>;
  return (
    <div className="space-y-5">
      <p
        role="note"
        className="flex items-start gap-2 rounded-lg border border-ink-200 bg-ink-50 px-3 py-2 text-[12.5px] text-ink-700 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-200"
      >
        <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span>{t('compliance.banner')}</span>
      </p>
      <ModelCardSection deploymentId={deploymentId} state={state.data} lang={lang} />
      <RiskSection deploymentId={deploymentId} state={state.data} lang={lang} />
      <RecordsSection deploymentId={deploymentId} state={state.data} lang={lang} />
    </div>
  );
}
