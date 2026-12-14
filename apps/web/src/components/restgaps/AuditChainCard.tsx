/** Workspace audit log: walk the tamper-evident chain and say whether anything was altered or removed. */
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ShieldCheck } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { restGapsApi, type AuditChainResult } from '@/api/restGaps';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

const TONE: Record<AuditChainResult['status'], ChipTone> = { ok: 'success', empty: 'neutral', broken: 'danger' };

export function AuditChainCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('restgaps');
  const check = useMutation({ mutationFn: () => restGapsApi.auditChain(wsId) });
  const r = check.data;
  const title = r ? t(`audit.${r.status}Title`) : null;
  return (
    <Card
      header={
        <>
          <ShieldCheck className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="platform.auditChain">{t('audit.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-3 text-sm text-ink-700 dark:text-ink-200">
        <p>{t('audit.lead')}</p>
        <div>
          <Button variant="primary" disabled={check.isPending} onClick={() => check.mutate()}>
            {check.isPending ? t('audit.checking') : t('audit.verify')}
          </Button>
        </div>
        {check.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {errorMessage(check.error)}
          </p>
        ) : null}
        {r ? (
          <div role="status" data-testid="audit-chain-result" className="space-y-1">
            <StatusChip tone={TONE[r.status]}>{title}</StatusChip>
            {r.status === 'ok' ? (
              <p>
                {t('audit.okBody', { entries: formatInteger(r.entries), from: formatInteger(r.verified_from_seq ?? 0) })}
              </p>
            ) : null}
            {r.status === 'empty' ? <p>{t('audit.emptyBody')}</p> : null}
            {r.status === 'broken' && r.first_bad ? (
              <p>
                {t('audit.brokenBody', {
                  seq: formatInteger(r.first_bad.seq),
                  reason: t(`audit.reason.${r.first_bad.reason}`),
                })}
              </p>
            ) : null}
            {r.head ? <p className="text-xs text-ink-500 dark:text-ink-400">{t('audit.last', { seq: formatInteger(r.head.seq) })}</p> : null}
            {r.unchained_rows > 0 ? (
              <p className="text-xs text-ink-500 dark:text-ink-400">{t('audit.unchained', { n: formatInteger(r.unchained_rows) })}</p>
            ) : null}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
