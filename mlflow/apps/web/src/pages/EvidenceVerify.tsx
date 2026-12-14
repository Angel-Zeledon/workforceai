/**
 * Verify an evidence pack: upload the ZIP, read "intact" or "altered" with the files that changed.
 * The server reads the file and does not keep it.
 */
import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { ShieldCheck } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { evidenceApi } from '@/api/endpoints';
import type { EvidenceVerifyResult, EvidenceVerifyStatus } from '@/api/types';
import { StatusChip, type ChipTone } from '@/components/deploy/StatusChip';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { HelpTip } from '@/components/ui/HelpTip';
import { PageHeader } from '@/components/ui/PageHeader';
import { formatDateTime } from '@/i18n/format';

const TONE: Record<EvidenceVerifyStatus, ChipTone> = {
  intact: 'success',
  altered: 'danger',
  unverified_key: 'warn',
  invalid: 'danger',
};
const BODY: Record<EvidenceVerifyStatus, string> = {
  intact: 'verify.intactBody',
  altered: 'verify.alteredBody',
  unverified_key: 'verify.unverifiedBody',
  invalid: 'verify.invalidBody',
};

function FileList({ title, files }: { title: string; files: string[] }) {
  if (files.length === 0) return null;
  return (
    <div>
      <p className="text-[12.5px] font-semibold text-ink-800 dark:text-ink-100">{title}</p>
      <ul className="mt-1 space-y-0.5 font-mono text-[12.5px] text-ink-700 dark:text-ink-200">
        {files.map((f) => (
          <li key={f} className="break-all">
            {f}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Result({ result }: { result: EvidenceVerifyResult }) {
  const { t } = useTranslation('deploy');
  const dyn = t as unknown as (key: string, opts?: Record<string, unknown>) => string;
  const f = result.files;
  const m = result.manifest;
  return (
    <Card
      header={
        <>
          <StatusChip tone={TONE[result.status]}>{dyn(`evidence.verify.result.${result.status}`)}</StatusChip>
          <span className="text-[13px] font-normal text-ink-600 dark:text-ink-300">
            {dyn(`evidence.${BODY[result.status]}`)}
          </span>
        </>
      }
    >
      <div className="space-y-3" data-testid="verify-result">
        {result.status !== 'invalid' && (
          <p className="text-[13px] text-ink-700 dark:text-ink-200">
            {t('evidence.verify.summary', { ok: f.ok, total: f.total })}
          </p>
        )}
        <FileList title={t('evidence.verify.modified')} files={f.modified} />
        <FileList title={t('evidence.verify.missing')} files={f.missing} />
        <FileList title={t('evidence.verify.extra')} files={f.extra} />
        {result.reasons.length > 0 && (
          <ul className="list-disc space-y-0.5 pl-5 text-[12.5px] text-ink-600 dark:text-ink-300">
            {result.reasons.map((r) => (
              <li key={r}>{dyn(`evidence.verify.reasons.${r}`, { defaultValue: r })}</li>
            ))}
          </ul>
        )}
        {m?.pack_id && (
          <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
            {t('evidence.verify.pack', {
              id: m.pack_id.slice(0, 8),
              when: m.generated_at ? formatDateTime(m.generated_at) : '-',
            })}
          </p>
        )}
        {result.signature.present && (
          <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
            <span className="font-mono">{t('evidence.verify.key', { id: result.signature.key_id ?? '-' })}</span>{' '}
            {result.signature.key_matches_server === null
              ? null
              : result.signature.key_matches_server
                ? t('evidence.verify.keyServer')
                : t('evidence.verify.keyOther')}
          </p>
        )}
      </div>
    </Card>
  );
}

export function EvidenceVerify() {
  const { t } = useTranslation('deploy');
  const [file, setFile] = useState<File | null>(null);
  const verify = useMutation({ mutationFn: (f: File) => evidenceApi.verify(f) });
  return (
    <div className="space-y-5">
      <PageHeader title={t('evidence.verify.title')} />
      <p className="max-w-3xl text-[13px] text-ink-600 dark:text-ink-300">{t('evidence.verify.intro')}</p>
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <div className="mb-1 flex items-center gap-1 text-[12.5px] font-medium text-ink-700 dark:text-ink-200">
              <label htmlFor="evidence-file">{t('evidence.verify.file')}</label>
              <HelpTip id="deploy.evidenceManifest" />
            </div>
            <input
              id="evidence-file"
              type="file"
              accept=".zip,application/zip"
              className="block text-[13px] text-ink-700 dark:text-ink-200"
              onChange={(e) => {
                setFile(e.target.files?.[0] ?? null);
                verify.reset();
              }}
            />
          </div>
          <Button
            variant="primary"
            icon={ShieldCheck}
            disabled={!file || verify.isPending}
            onClick={() => file && verify.mutate(file)}
          >
            {verify.isPending ? t('evidence.verify.running') : t('evidence.verify.run')}
          </Button>
        </div>
        {verify.error ? (
          <p role="alert" className="mt-2 text-[12.5px] text-danger-700 dark:text-danger-400">
            {errorMessage(verify.error)}
          </p>
        ) : null}
      </Card>
      {verify.data && <Result result={verify.data} />}
    </div>
  );
}
