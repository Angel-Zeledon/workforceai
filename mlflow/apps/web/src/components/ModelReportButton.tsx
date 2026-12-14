/**
 * "Report for my boss": a one-click PDF that explains a trained model in plain
 * words. The language starts as the interface language and can be changed
 * next to the button. Progress and errors (with Retry) show in the downloads
 * tray, like every other download; the button also shows both states.
 */
import { FileText, Loader2 } from 'lucide-react';
import { useId, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ReportLang } from '@/api/downloads';
import { buttonClass } from '@/components/ui/buttonStyles';
import { HelpTip } from '@/components/ui/HelpTip';
import {
  reportKey,
  uiReportLang,
  useModelReport,
  type DownloadableModel,
} from '@/hooks/useModelDownload';
import { errorMessage } from '@/api/client';
import { useDownloadRunning, useDownloads } from '@/state/downloads';

export function ModelReportButton({
  model,
  compact = false,
}: {
  model: DownloadableModel;
  compact?: boolean;
}) {
  const { t } = useTranslation('runs');
  const [lang, setLang] = useState<ReportLang>(uiReportLang);
  const report = useModelReport();
  const key = reportKey(model, lang);
  const running = useDownloadRunning(key);
  const failure = useDownloads((s) => s.items.find((i) => i.key === key && i.status === 'error'));
  const langId = useId();
  const unfinished = !!model.status && model.status !== 'succeeded';
  const Icon = running ? Loader2 : FileText;
  return (
    <span className="inline-flex flex-wrap items-center gap-1" title={unfinished ? t('modelReport.noModel') : undefined}>
      <button
        type="button"
        // The name starts with the visible words (WCAG 2.5.3) and adds the model.
        aria-label={running ? `${t('modelReport.generating')} ${model.name}` : t('modelReport.aria', { model: model.name })}
        disabled={unfinished || running}
        onClick={() => void report(model, lang)}
        className={buttonClass('secondary', compact ? '!px-2 !py-1 !text-[12.5px]' : '')}
      >
        <Icon
          aria-hidden
          className={`h-4 w-4 shrink-0 ${running ? 'animate-spin motion-reduce:animate-none' : ''}`}
        />
        <span>{running ? t('modelReport.generating') : t('modelReport.button')}</span>
      </button>
      <label htmlFor={langId} className="sr-only">
        {t('modelReport.language')}
      </label>
      <select
        id={langId}
        value={lang}
        onChange={(e) => setLang(e.target.value === 'es' ? 'es' : 'en')}
        className="rounded-lg border border-ink-200 bg-white px-1.5 py-1 text-[12.5px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
      >
        <option value="es">{t('modelReport.langEs')}</option>
        <option value="en">{t('modelReport.langEn')}</option>
      </select>
      <HelpTip id="runs.modelReport" />
      {failure && (
        <span role="alert" className="basis-full text-[12.5px] text-red-600 dark:text-red-400">
          {t('modelReport.failed', { error: errorMessage(failure.error) })}
        </span>
      )}
    </span>
  );
}
