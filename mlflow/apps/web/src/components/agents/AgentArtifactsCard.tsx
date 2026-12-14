/** Files a compute agent sent for a trial, what became of each, and the download of a verified ONNX graph. */
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { saveBlob } from '@/api/downloads';
import { errorMessage } from '@/api/errors';
import { trialInsightsApi, type AgentArtifact } from '@/api/trialInsights';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { formatBytes, formatDateTime } from '@/i18n/format';

const STATUSES = ['quarantined', 'verified', 'rejected', 'unverified'];

function StatusChip({ status }: { status: string }) {
  const { t } = useTranslation('runs');
  const known = STATUSES.includes(status) ? status : 'unverified';
  return (
    <span className="pill-neutral" title={(t as unknown as (k: string, o?: Record<string, unknown>) => string)(`agentArtifacts.hint.${known}`)}>
      {(t as unknown as (k: string, o?: Record<string, unknown>) => string)(`agentArtifacts.status.${known}`)}
    </span>
  );
}

export function AgentArtifactsCard({ runId, trialId }: { runId: string; trialId: string }) {
  const { t } = useTranslation('runs');
  const list = useQuery({
    queryKey: ['agent-artifacts', runId, trialId],
    queryFn: () => trialInsightsApi.agentArtifacts(runId, trialId),
    retry: false,
  });
  const download = useMutation({
    mutationFn: async (a: AgentArtifact) => {
      const blob = await trialInsightsApi.downloadArtifact(runId, trialId, a.id);
      saveBlob(blob, `model-${trialId.slice(0, 8)}.onnx`);
    },
  });
  if (!list.data || list.data.length === 0) return null;
  return (
    <Card
      className="mt-4"
      header={
        <>
          <WithHelp id="runs.agentArtifacts">{t('agentArtifacts.title')}</WithHelp>
        </>
      }
    >
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('agentArtifacts.lead')}</p>
      <ul className="mt-3 divide-y divide-ink-100 text-sm dark:divide-ink-800">
        {list.data.map((a) => (
          <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <div className="min-w-0 space-y-0.5">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono">{a.kind}</span>
                <StatusChip status={a.status} />
                <span className="text-xs text-ink-500">{formatBytes(a.size_bytes)}</span>
                {a.created_at && <span className="text-xs text-ink-500">{formatDateTime(a.created_at)}</span>}
              </div>
              <div className="inline-flex items-center gap-1 font-mono text-[11px] text-ink-500 break-all">
                {a.sha256 ?? '-'}
                <HelpTip id="runs.agentArtifactSha" />
              </div>
              {a.detail && <p className="text-xs text-ink-500">{a.detail}</p>}
            </div>
            {a.kind === 'onnx' && a.status === 'verified' && (
              <Button disabled={download.isPending} onClick={() => download.mutate(a)}>
                {t('agentArtifacts.download')}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {download.error && (
        <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">{errorMessage(download.error)}</p>
      )}
    </Card>
  );
}
