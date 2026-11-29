/**
 * Download of one trained model: a one-click button (the model file) and a
 * menu with the other formats. Any model of a run, not only the winner; when
 * there is no file the button is disabled and says why.
 */
import { ChevronDown, Download, Loader2 } from 'lucide-react';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { buttonClass } from '@/components/ui/buttonStyles';
import { OverflowMenu } from '@/components/ui/OverflowMenu';
import {
  downloadKey,
  useModelDownload,
  useModelFormats,
  useNoFileReason,
  type DownloadableModel,
} from '@/hooks/useModelDownload';
import { useOnnxSupport } from '@/hooks/useOnnxSupport';
import { useDownloadRunning } from '@/state/downloads';

/** Button + format menu. `compact` (table rows) hides the text on narrow screens, `iconOnly` always. */
export function ModelDownloadButton({
  model,
  compact = false,
  iconOnly = false,
}: {
  model: DownloadableModel;
  compact?: boolean;
  iconOnly?: boolean;
}) {
  const { t } = useTranslation('runs');
  const download = useModelDownload();
  const formats = useModelFormats();
  const reason = useNoFileReason()(model);
  const running = useDownloadRunning(downloadKey(model, 'model'));
  // ONNX support is asked once, when the menu is first opened.
  const [opened, setOpened] = useState(false);
  const onnx = useOnnxSupport(model.runId, model.trialId, opened && !reason);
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
          <span className={iconOnly ? 'sr-only' : compact ? 'hidden lg:inline' : undefined}>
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
          items={formats(model, onnx)}
          onOpenChange={(open) => open && setOpened(true)}
        />
      )}
    </span>
  );
}
