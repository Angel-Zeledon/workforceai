import { useState } from 'react';
import { Download, FileArchive, FileCode, Package, ShieldAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { runsApi } from '@/api/endpoints';
import type { TrialExportFormat } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { onnxRefusal, useOnnxSupport } from '@/hooks/useOnnxSupport';
import { EdgeExportCard } from './EdgeExportCard';
import { safeStem } from './deployExport.helpers';

interface Format {
  format: TrialExportFormat;
  /** File-format name; `bundle` is translated at render time. */
  label: string;
  hint: 'download.formats.joblib' | 'download.formats.pickle' | 'download.formats.onnx' | 'download.formats.bundle';
  ext: string;
  icon: typeof Download;
}

const FORMATS: Format[] = [
  {
    format: 'joblib',
    label: 'joblib',
    hint: 'download.formats.joblib',
    ext: 'joblib',
    icon: Package,
  },
  {
    format: 'pickle',
    label: 'pickle',
    hint: 'download.formats.pickle',
    ext: 'pkl',
    icon: Package,
  },
  {
    format: 'onnx',
    label: 'ONNX',
    hint: 'download.formats.onnx',
    ext: 'onnx',
    icon: FileCode,
  },
  {
    format: 'bundle',
    label: 'Full bundle (zip)',
    hint: 'download.formats.bundle',
    ext: 'zip',
    icon: FileArchive,
  },
];

export function DownloadTab({
  runId,
  trialId,
  modelId,
}: {
  runId: string;
  trialId: string;
  modelId: string;
}) {
  const { t } = useTranslation('deploy');
  const labelOf = (f: Format) => (f.format === 'bundle' ? t('download.formats.bundleLabel') : f.label);
  const [busy, setBusy] = useState<TrialExportFormat | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Formats the server refused for a trial (e.g. ONNX not convertible), with its reason.
  const [refused, setRefused] = useState<Record<string, string>>({});
  const refusedKey = (f: TrialExportFormat) => `${trialId}:${f}`;
  // ONNX cannot represent every pipeline: ask first and say why, instead of failing on click.
  const onnx = useOnnxSupport(runId, trialId, true);
  const onnxReason =
    onnx && !onnx.supported ? (onnxRefusal(onnx) ?? t('download.onnxUnavailable')) : undefined;

  const download = async (f: Format) => {
    setBusy(f.format);
    setError(null);
    try {
      const stem = safeStem(modelId);
      const name = f.format === 'bundle' ? `${stem}_bundle.zip` : `${stem}.${f.ext}`;
      await runsApi.trialExport(runId, trialId, f.format, name);
    } catch (err) {
      const msg = errorMessage(err);
      const status = (err as { response?: { status?: number } }).response?.status;
      if (status === 422) setRefused((r) => ({ ...r, [refusedKey(f.format)]: msg }));
      else setError(msg);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      <p className="text-[13px] text-ink-600 dark:text-ink-300">
        {t('download.intro')}
      </p>
      <ul className="grid gap-2.5 sm:grid-cols-2">
        {FORMATS.map((f) => {
          const reason = refused[refusedKey(f.format)] ?? (f.format === 'onnx' ? onnxReason : undefined);
          return (
            <li
              key={f.format}
              className="flex items-start gap-3 rounded-xl border border-[#ececef] p-3 dark:border-ink-800"
            >
              <f.icon className="mt-0.5 h-4 w-4 shrink-0 text-ink-500" aria-hidden />
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">
                  {labelOf(f)}
                </div>
                <p className="text-[12px] text-ink-500">{reason ?? t(f.hint)}</p>
                <Button
                  className="mt-2"
                  icon={Download}
                  disabled={!!reason || busy !== null}
                  title={reason}
                  onClick={() => void download(f)}
                  aria-label={t('download.aria', { label: labelOf(f) })}
                >
                  {busy === f.format ? t('download.preparing') : t('actions.download', { ns: 'common' })}
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
      <EdgeExportCard runId={runId} trialId={trialId} modelId={modelId} />
      {error && (
        <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-400">
          {t('download.failed', { error })}
        </p>
      )}
      <p className="flex items-start gap-2 text-[12px] text-ink-500">
        <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
        {t('download.trustWarning')}
      </p>
    </div>
  );
}
