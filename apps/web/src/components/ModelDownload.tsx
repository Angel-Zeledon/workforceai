/**
 * Download of one trained model: a one-click button (the model file) and a
 * menu with the other formats. Any model of a run, not only the winner; when
 * there is no file the button is disabled and says why.
 */
import { ChevronDown, Download, Loader2 } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import {
  kitFilename,
  kitPath,
  modelFilename,
  modelPath,
  type ModelFormat,
} from '@/api/downloads';
import { KIT_TARGETS } from '@/components/deploy/deployExport.helpers';
import { buttonClass } from '@/components/ui/buttonStyles';
import { OverflowMenu, type MenuEntry } from '@/components/ui/OverflowMenu';
import { useDownloadRunning, useDownloads } from '@/state/downloads';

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
const keyOf = (m: DownloadableModel, format: string) => `${m.trialId}:${format}`;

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

/** Starts the one-click download (the stored model file). */
export function useModelDownload(): (m: DownloadableModel, format?: ModelFormat) => Promise<boolean> {
  const start = useDownloads((s) => s.start);
  return (m, format = 'model') =>
    start({
      key: keyOf(m, format),
      label: m.name,
      path: modelPath(m.runId, m.trialId, format),
      filename: modelFilename(fileStem(m), m.runId, format),
      expectedBytes: format === 'model' ? m.sizeBytes : null,
    });
}

/** Every format as menu entries (row menu, run / model page headers). */
export function useModelFormats(): (m: DownloadableModel) => MenuEntry[] {
  const { t } = useTranslation('runs');
  const { t: td } = useTranslation('deploy');
  const download = useModelDownload();
  const start = useDownloads((s) => s.start);
  const items = useDownloads((s) => s.items);
  const noFile = useNoFileReason();
  return (m) => {
    const reason = noFile(m);
    const entry = (format: ModelFormat, label: string, ext: string): MenuEntry => {
      const tried = items.find((i) => i.key === keyOf(m, format));
      // The server said it cannot make this format for this model.
      const refused = tried?.errorStatus === 422 ? errorMessage(tried.error) : null;
      return {
        label,
        hint: refused ? t('downloads.notPossible') : ext,
        title: reason ?? refused ?? undefined,
        disabled: !!reason || !!refused || tried?.status === 'running',
        onSelect: () => void download(m, format),
      };
    };
    return [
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
          disabled: !!reason || items.some((i) => i.key === keyOf(m, k.target) && i.status === 'running'),
          onSelect: () =>
            void start({
              key: keyOf(m, k.target),
              label: `${m.name} · ${k.label}`,
              path: kitPath(m.runId, m.trialId, k.target),
              filename: kitFilename(fileStem(m), m.runId, k.target),
            }),
        }),
      ),
    ];
  };
}

/** Button + format menu. `compact` (table rows) hides the text on narrow screens. */
export function ModelDownloadButton({ model, compact = false }: { model: DownloadableModel; compact?: boolean }) {
  const { t } = useTranslation('runs');
  const download = useModelDownload();
  const formats = useModelFormats();
  const reason = useNoFileReason()(model);
  const running = useDownloadRunning(keyOf(model, 'model'));
  const Icon = running ? Loader2 : Download;
  const label = t('downloads.downloadModel', { model: model.name });
  return (
    <span className="inline-flex items-center gap-1">
      {/* The wrapper carries the reason: a disabled button shows no tooltip. */}
      <span title={reason ?? label}>
        <button
          type="button"
          aria-label={label}
          aria-describedby={reason ? `no-file-${model.trialId}` : undefined}
          disabled={!!reason || running}
          onClick={() => void download(model)}
          className={buttonClass('secondary', compact ? '!px-2 !py-1 !text-[12.5px]' : '')}
        >
          <Icon
            aria-hidden
            className={`h-4 w-4 shrink-0 ${running ? 'animate-spin motion-reduce:animate-none' : ''}`}
          />
          <span className={compact ? 'hidden lg:inline' : undefined}>
            {running ? t('downloads.downloading') : t('actions.download', { ns: 'common' })}
          </span>
        </button>
        {reason && (
          <span id={`no-file-${model.trialId}`} className="sr-only">
            {reason}
          </span>
        )}
      </span>
      {!reason && (
        <OverflowMenu
          floating
          small
          icon={ChevronDown}
          aria-label={t('downloads.formatsAria', { model: model.name })}
          items={formats(model)}
        />
      )}
    </span>
  );
}
