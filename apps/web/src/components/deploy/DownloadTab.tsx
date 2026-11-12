import { useState } from 'react';
import { Download, FileArchive, FileCode, Package, ShieldAlert } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { runsApi } from '@/api/endpoints';
import type { TrialExportFormat } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { safeStem } from './deployExport.helpers';

interface Format {
  format: TrialExportFormat;
  label: string;
  hint: string;
  ext: string;
  icon: typeof Download;
}

const FORMATS: Format[] = [
  {
    format: 'joblib',
    label: 'joblib',
    hint: 'Python pipeline, recommended for scikit-learn.',
    ext: 'joblib',
    icon: Package,
  },
  {
    format: 'pickle',
    label: 'pickle',
    hint: 'Plain Python pickle of the fitted pipeline.',
    ext: 'pkl',
    icon: Package,
  },
  {
    format: 'onnx',
    label: 'ONNX',
    hint: 'Portable runtime format, when the model family supports it.',
    ext: 'onnx',
    icon: FileCode,
  },
  {
    format: 'bundle',
    label: 'Full bundle (zip)',
    hint: 'Pipeline, Python script, requirements, schema and README.',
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
  const [busy, setBusy] = useState<TrialExportFormat | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Formats the server refused for a trial (e.g. ONNX not convertible), with its reason.
  const [refused, setRefused] = useState<Record<string, string>>({});
  const refusedKey = (f: TrialExportFormat) => `${trialId}:${f}`;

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
        Download the trained model as a file and use it anywhere.
      </p>
      <ul className="grid gap-2.5 sm:grid-cols-2">
        {FORMATS.map((f) => {
          const reason = refused[refusedKey(f.format)];
          return (
            <li
              key={f.format}
              className="flex items-start gap-3 rounded-xl border border-[#ececef] p-3 dark:border-ink-800"
            >
              <f.icon className="mt-0.5 h-4 w-4 shrink-0 text-ink-500" aria-hidden />
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">
                  {f.label}
                </div>
                <p className="text-[12px] text-ink-500">{reason ?? f.hint}</p>
                <Button
                  className="mt-2"
                  icon={Download}
                  disabled={!!reason || busy !== null}
                  title={reason}
                  onClick={() => void download(f)}
                  aria-label={`Download ${f.label}`}
                >
                  {busy === f.format ? 'Preparing...' : 'Download'}
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
      {error && (
        <p role="alert" className="text-[12px] text-danger-600">
          Download failed: {error}
        </p>
      )}
      <p className="flex items-start gap-2 text-[12px] text-ink-500">
        <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
        Model files run code when loaded - only load files you trust.
      </p>
    </div>
  );
}
