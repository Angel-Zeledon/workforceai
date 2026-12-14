/**
 * Edge bundle: a quantized ONNX model (optionally ORT format) for devices.
 * Preview shows size before/after and how often the quantized model agrees
 * with the original; a bundle that disagrees needs an explicit OK to download.
 */
import { useState } from 'react';
import { Download, Eye, Smartphone } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { parseApiError } from '@/api/errors';
import { runsApi } from '@/api/endpoints';
import type { EdgeExportPreview, EdgeQuantization } from '@/api/types';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatBytes, formatPercent } from '@/i18n/format';
import { safeStem } from './deployExport.helpers';

const QUANT: EdgeQuantization[] = ['dynamic_int8', 'dynamic_uint8', 'none'];

export function EdgeExportCard({ runId, trialId, modelId }: { runId: string; trialId: string; modelId: string }) {
  const { t } = useTranslation('deploy');
  const [quant, setQuant] = useState<EdgeQuantization>('dynamic_int8');
  const [ort, setOrt] = useState(false);
  const [accept, setAccept] = useState(false);
  const [needAccept, setNeedAccept] = useState(false);
  const [preview, setPreview] = useState<EdgeExportPreview | null>(null);
  const [busy, setBusy] = useState<'preview' | 'download' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reset = () => {
    setPreview(null);
    setNeedAccept(false);
    setAccept(false);
    setError(null);
  };

  const runPreview = async () => {
    setBusy('preview');
    setError(null);
    try {
      const p = await runsApi.edgeExportPreview(runId, trialId, quant);
      setPreview(p);
      setNeedAccept(!p.parity.passed);
    } catch (err) {
      if (parseApiError(err).code === 'edge_quantization_mismatch') setNeedAccept(true);
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const download = async () => {
    setBusy('download');
    setError(null);
    try {
      await runsApi.edgeExport(
        runId,
        trialId,
        { quantization: quant, ort_format: ort, accept_mismatch: accept },
        `${safeStem(modelId)}_edge.zip`,
      );
    } catch (err) {
      // The body of a failed download is a blob; the preview already told us when the model disagrees.
      if (parseApiError(err).code === 'edge_quantization_mismatch') setNeedAccept(true);
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const agreement = preview?.parity.agreement ?? null;
  const blocked = needAccept && !accept;

  return (
    <div className="space-y-2.5 rounded-xl border border-[#ececef] p-3 dark:border-ink-800">
      <div className="flex items-start gap-3">
        <Smartphone className="mt-0.5 h-4 w-4 shrink-0 text-ink-500" aria-hidden />
        <div className="min-w-0 flex-1 space-y-2">
          <div>
            <div className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">{t('download.edge.title')}</div>
            <p className="text-[12px] text-ink-500">{t('download.edge.hint')}</p>
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div className="space-y-1">
              <span className="inline-flex items-center gap-1">
<label htmlFor="edge-quant" className="text-[12px] font-medium text-ink-600 dark:text-ink-300">
                {t('download.edge.quantization')}
              </label>
<HelpTip id="deploy.edgeQuantization" />
</span>
              <Select
                id="edge-quant"
                value={quant}
                onChange={(v) => {
                  setQuant(v as EdgeQuantization);
                  reset();
                }}
                options={QUANT.map((q) => ({ value: q, label: t(`download.edge.quant.${q}`) }))}
              />
            </div>
            <div className="flex items-start gap-1">
<label className="flex items-center gap-2 pb-1.5 text-[13px] text-ink-800 dark:text-ink-100">
              <input type="checkbox" checked={ort} onChange={(e) => setOrt(e.target.checked)} />
              {t('download.edge.ort')}
            </label>
<HelpTip id="deploy.edgeOrt" />
</div>
          </div>
          {preview && (
            <p role="status" className="text-[12px] text-ink-700 dark:text-ink-200">
              {t('download.edge.sizes', {
                before: formatBytes(preview.size_before),
                after: formatBytes(preview.size_after),
              })}
              {agreement != null ? ` · ${t('download.edge.agreement', { value: formatPercent(agreement) })}` : ''}
              {preview.effect ? ` · ${preview.effect}` : ''}
            </p>
          )}
          {needAccept && (
            <div className="flex items-start gap-1">
<label className="flex items-start gap-2 text-[12px] text-amber-800 dark:text-amber-200">
              <input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} />
              <span>{t('download.edge.accept')}</span>
            </label>
<HelpTip id="deploy.edgeParity" />
</div>
          )}
          <div className="flex flex-wrap gap-2">
            <Button icon={Eye} disabled={busy !== null} onClick={() => void runPreview()}>
              {busy === 'preview' ? t('download.preparing') : t('download.edge.preview')}
            </Button>
            <Button
              icon={Download}
              disabled={busy !== null || blocked}
              aria-label={t('download.edge.downloadAria')}
              onClick={() => void download()}
            >
              {busy === 'download' ? t('download.preparing') : t('actions.download', { ns: 'common' })}
            </Button>
          </div>
          {error && (
            <p role="alert" className="text-[12px] text-danger-700 dark:text-danger-400">
              {t('download.failed', { error })}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
