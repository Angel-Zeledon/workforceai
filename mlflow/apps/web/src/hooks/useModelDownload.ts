/** Downloading one trained model: the model file, or another format of it. */
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import {
  kitFilename,
  kitPath,
  modelFilename,
  modelPath,
  reportFilename,
  reportPath,
  type ModelFormat,
  type ReportLang,
} from '@/api/downloads';
import { KIT_TARGETS } from '@/components/deploy/deployExport.helpers';
import type { MenuEntry } from '@/components/ui/OverflowMenu';
import { currentLanguage } from '@/i18n';
import { onnxRefusal } from '@/hooks/useOnnxSupport';
import type { OnnxSupport } from '@/api/endpoints';
import { useDownloads } from '@/state/downloads';

export interface DownloadableModel {
  runId: string;
  trialId: string;
  modelId: string;
  /** Name shown in the tray and in the accessible names. */
  name: string;
  isBaseline?: boolean;
  status?: string;
  hasArtifact: boolean;
  sizeBytes?: number | null;
}

const fileStem = (m: DownloadableModel) => (m.isBaseline ? 'baseline' : m.modelId);
/** Key of a model's download in the tray. */
export const downloadKey = (m: DownloadableModel, format: string) => `${m.trialId}:${format}`;

/** Why a model cannot be downloaded, in words; `null` when it can. */
export function useNoFileReason(): (m: DownloadableModel) => string | null {
  const { t } = useTranslation('runs');
  return (m) => {
    if (m.hasArtifact) return null;
    if (m.status === 'failed') return t('downloads.reason.failed');
    if (m.status === 'queued' || m.status === 'running') return t('downloads.reason.training');
    if (m.status === 'cancelled') return t('downloads.reason.cancelled');
    return t('downloads.reason.missing');
  };
}

/** Language of the interface as a report language (English unless it is Spanish). */
export const uiReportLang = (): ReportLang => (currentLanguage() === 'es' ? 'es' : 'en');
/** Key of a model's report in the tray. */
export const reportKey = (m: DownloadableModel, lang: ReportLang) => `${m.trialId}:report:${lang}`;

/** Starts the download of the plain-language PDF report of a model. */
export function useModelReport(): (m: DownloadableModel, lang?: ReportLang) => Promise<boolean> {
  const start = useDownloads((s) => s.start);
  const { t } = useTranslation('runs');
  return (m, lang = uiReportLang()) =>
    start({
      key: reportKey(m, lang),
      label: `${t('modelReport.buttonShort')} · ${m.name}`,
      path: reportPath(m.runId, m.trialId, lang),
      filename: reportFilename(m.modelId, m.runId, lang),
    });
}

/** Starts the one-click download (the stored model file). */
export function useModelDownload(): (m: DownloadableModel, format?: ModelFormat) => Promise<boolean> {
  const start = useDownloads((s) => s.start);
  return (m, format = 'model') =>
    start({
      key: downloadKey(m, format),
      label: m.name,
      path: modelPath(m.runId, m.trialId, format),
      filename: modelFilename(fileStem(m), m.runId, format),
      expectedBytes: format === 'model' ? m.sizeBytes : null,
    });
}

/**
 * Every format as menu entries (row menu, run / model page headers).
 *
 * `onnx` is what the server said about ONNX for this model (see
 * `useOnnxSupport`): when it cannot be made, the entry is disabled with the reason.
 */
export function useModelFormats(): (m: DownloadableModel, onnx?: OnnxSupport | null) => MenuEntry[] {
  const { t } = useTranslation('runs');
  const { t: td } = useTranslation('deploy');
  const download = useModelDownload();
  const report = useModelReport();
  const start = useDownloads((s) => s.start);
  const items = useDownloads((s) => s.items);
  const noFile = useNoFileReason();
  return (m, onnx) => {
    const reason = noFile(m);
    const entry = (format: ModelFormat, label: string, ext: string): MenuEntry => {
      const tried = items.find((i) => i.key === downloadKey(m, format));
      // The server said it cannot make this format for this model.
      const refused =
        (tried?.errorStatus === 422 ? errorMessage(tried.error) : null) ??
        (format === 'onnx' && onnx && !onnx.supported
          ? (onnxRefusal(onnx) ?? t('downloads.notPossible'))
          : null);
      return {
        label,
        hint: refused ? t('downloads.notPossible') : ext,
        title: reason ?? refused ?? undefined,
        disabled: !!reason || !!refused || tried?.status === 'running',
        onSelect: () => void download(m, format),
      };
    };
    const canReport = m.status ? m.status === 'succeeded' : true;
    return [
      {
        label: t('modelReport.menu'),
        hint: '.pdf',
        title: canReport ? undefined : t('modelReport.noModel'),
        disabled:
          !canReport ||
          items.some((i) => i.key === reportKey(m, uiReportLang()) && i.status === 'running'),
        onSelect: () => void report(m),
      },
      { type: 'separator' },
      { type: 'heading', label: t('downloads.menu.model') },
      entry('model', t('downloads.menu.file'), '.pkl'),
      entry('joblib', 'joblib', '.joblib'),
      entry('pickle', 'pickle', '.pickle'),
      entry('onnx', 'ONNX', '.onnx'),
      { type: 'separator' },
      { type: 'heading', label: t('downloads.menu.use') },
      entry('bundle', t('downloads.menu.bundle'), '.zip'),
      entry('python_script', t('downloads.menu.script'), '.py'),
      { type: 'separator' },
      { type: 'heading', label: t('downloads.menu.kit') },
      ...KIT_TARGETS.map(
        (k): MenuEntry => ({
          label: k.label,
          hint: '.zip',
          title: reason ?? td(k.descriptionKey),
          disabled: !!reason || items.some((i) => i.key === downloadKey(m, k.target) && i.status === 'running'),
          onSelect: () =>
            void start({
              key: downloadKey(m, k.target),
              label: `${m.name} · ${k.label}`,
              path: kitPath(m.runId, m.trialId, k.target),
              filename: kitFilename(fileStem(m), m.runId, k.target),
            }),
        }),
      ),
    ];
  };
}
