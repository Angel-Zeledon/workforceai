/**
 * "Evidence" tab of a deployment: generate a signed evidence pack for auditors, follow its build
 * and download it. Documentation support, not a certification; the intro says so.
 */
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Download, FileCheck2, Info } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import { fetchFile, saveBlob } from '@/api/downloads';
import { evidenceApi, evidencePaths } from '@/api/endpoints';
import type { EvidencePack, EvidencePackStatus } from '@/api/types';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip, WithHelp } from '@/components/ui/HelpTip';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { formatBytes, formatDateTime } from '@/i18n/format';

const TONE: Record<EvidencePackStatus, ChipTone> = {
  queued: 'neutral',
  running: 'accent',
  succeeded: 'success',
  failed: 'danger',
};
const PERIODS = ['30', '90', '365', 'custom'] as const;
const DATE =
  'rounded-lg border border-ink-200 bg-white px-2.5 py-1.5 text-[13px] text-ink-900 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100';

const isActive = (p: EvidencePack) => p.status === 'queued' || p.status === 'running';

function PackRow({ pack }: { pack: EvidencePack }) {
  const { t, i18n } = useTranslation('deploy');
  const dyn = t as unknown as (key: string, opts?: Record<string, unknown>) => string;
  const [error, setError] = useState<unknown>(null);
  const parts = pack.providers ?? [];
  const count = (s: string) => parts.filter((p) => p.status === s).length;
  const download = async () => {
    setError(null);
    try {
      const { blob } = await fetchFile(evidencePaths.download(pack.id));
      saveBlob(blob, `evidence-pack-${pack.id.slice(0, 8)}.zip`);
    } catch (err) {
      setError(err);
    }
  };
  const failedText = pack.error_code
    ? i18n.t(`codes.${pack.error_code}`, { ns: 'errors', defaultValue: t('evidence.failedHint') })
    : t('evidence.failedHint');
  return (
    <li className="space-y-1.5 px-3.5 py-3" data-testid="evidence-row">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <StatusChip tone={TONE[pack.status]}>{dyn(`evidence.status.${pack.status}`)}</StatusChip>
        <span className="text-[13px] font-medium text-ink-900 dark:text-ink-50">
          {t('evidence.period_range', {
            from: formatDateTime(pack.period_start),
            to: formatDateTime(pack.period_end),
          })}
        </span>
        <span className="text-[12.5px] text-ink-500 dark:text-ink-400">
          {t('evidence.createdBy', {
            when: formatDateTime(pack.created_at),
            who: pack.requested_by ?? '-',
          })}
        </span>
        {pack.status === 'succeeded' && (
          <Button className="ml-auto" icon={Download} onClick={() => void download()}>
            {t('evidence.download')}
          </Button>
        )}
      </div>
      {pack.status === 'succeeded' && (
        <p className="flex flex-wrap items-center gap-x-3 text-[12.5px] text-ink-600 dark:text-ink-300">
          <span>{t('evidence.files', { n: pack.file_count ?? 0 })}</span>
          <span>{formatBytes(pack.size_bytes)}</span>
          <span className="font-mono">{t('evidence.keyId', { id: pack.key_id ?? '-' })}</span>
          <span>
            {t('evidence.parts', { ok: count('ok'), empty: count('empty'), failed: count('failed') })}
          </span>
        </p>
      )}
      {pack.status === 'failed' && (
        <p role="alert" className="text-[12.5px] text-danger-700 dark:text-danger-400">
          {failedText}
        </p>
      )}
      {error ? (
        <p role="alert" className="text-[12.5px] text-danger-700 dark:text-danger-400">
          {errorMessage(error)}
        </p>
      ) : null}
    </li>
  );
}

export function EvidencePanel({ deploymentId }: { deploymentId: string }) {
  const { t, i18n } = useTranslation('deploy');
  const qc = useQueryClient();
  const lang: 'en' | 'es' = i18n.language?.startsWith('es') ? 'es' : 'en';
  const [period, setPeriod] = useState<(typeof PERIODS)[number]>('90');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const list = useQuery({
    queryKey: ['evidence', deploymentId],
    queryFn: () => evidenceApi.list(deploymentId),
    retry: false,
    // Follow a pack that is being built, then stop.
    refetchInterval: (q) => (q.state.data?.some(isActive) ? 3000 : false),
  });
  const create = useMutation({
    mutationFn: () => {
      const body =
        period === 'custom'
          ? {
              lang,
              period_start: from ? new Date(`${from}T00:00:00Z`).toISOString() : undefined,
              period_end: to ? new Date(`${to}T23:59:59Z`).toISOString() : undefined,
            }
          : {
              lang,
              period_start: new Date(Date.now() - Number(period) * 86_400_000).toISOString(),
            };
      return evidenceApi.create(deploymentId, body);
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['evidence', deploymentId] }),
  });
  const restricted = list.isError && parseApiError(list.error).code === 'evidence_role_required';
  const packs = list.data ?? [];
  const busy = packs.some(isActive);
  const periodOptions = PERIODS.map((p) => ({
    value: p,
    label: p === 'custom' ? t('evidence.periodCustom') : t('evidence.periodDays', { n: p }),
  }));
  return (
    <div className="space-y-5">
      <p
        role="note"
        className="flex items-start gap-2 rounded-lg border border-ink-200 bg-ink-50 px-3 py-2 text-[12.5px] text-ink-700 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-200"
      >
        <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span>{t('evidence.intro')}</span>
      </p>
      {restricted ? (
        <p role="note" className="text-[13px] text-ink-600 dark:text-ink-300">
          {t('evidence.restricted')}
        </p>
      ) : list.isError ? (
        <RetryErrorCard
          title={t('evidence.loadError')}
          error={list.error}
          onRetry={() => void list.refetch()}
        />
      ) : (
        <>
          <Card
            header={
              <WithHelp id="deploy.evidenceSignature">
                <span>{t('evidence.title')}</span>
              </WithHelp>
            }
          >
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label htmlFor="evidence-period" className="mb-1 block text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                  {t('evidence.period')}
                </label>
                <Select
                  id="evidence-period"
                  options={periodOptions}
                  value={period}
                  onChange={(v) => setPeriod(v as (typeof PERIODS)[number])}
                />
              </div>
              {period === 'custom' && (
                <>
                  <label className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                    {t('evidence.from')}
                    <input type="date" className={`${DATE} mt-1 block`} value={from} onChange={(e) => setFrom(e.target.value)} />
                  </label>
                  <label className="text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
                    {t('evidence.to')}
                    <input type="date" className={`${DATE} mt-1 block`} value={to} onChange={(e) => setTo(e.target.value)} />
                  </label>
                </>
              )}
              <Button
                variant="primary"
                icon={FileCheck2}
                disabled={create.isPending || busy}
                onClick={() => create.mutate()}
              >
                {create.isPending ? t('evidence.generating') : t('evidence.generate')}
              </Button>
              <Link
                to="/evidence/verify"
                className="inline-flex items-center gap-1 text-[13px] text-accent-700 hover:underline dark:text-accent-400"
              >
                {t('evidence.verifyLink')}
              </Link>
              <HelpTip id="deploy.evidenceManifest" />
            </div>
            {create.error ? (
              <p role="alert" className="mt-2 text-[12.5px] text-danger-700 dark:text-danger-400">
                {errorMessage(create.error)}
              </p>
            ) : null}
          </Card>
          <Card header={<span>{t('evidence.listTitle')}</span>}>
            {list.isLoading ? (
              <p className="text-[13px] text-ink-500">…</p>
            ) : packs.length === 0 ? (
              <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('evidence.empty')}</p>
            ) : (
              <ul className="-mx-3.5 -my-3 divide-y divide-[#f1f1f3] dark:divide-ink-800">
                {packs.map((p) => (
                  <PackRow key={p.id} pack={p} />
                ))}
              </ul>
            )}
          </Card>
        </>
      )}
    </div>
  );
}
