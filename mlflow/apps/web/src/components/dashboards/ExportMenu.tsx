/** "Export" menu of a dashboard: PNG or PDF of the current filters (and cross filters), in the UI language. */
import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsDepthApi, saveBlob, type ExportFormat } from '@/api/dashboardsDepth';
import type { RenderFilters } from '@/api/dashboardTypes';
import { HelpTip } from '@/components/ui/HelpTip';

export function ExportMenu({ dashboardId, filters, version }: { dashboardId: string; filters: RenderFilters; version?: number }) {
  const { t, i18n } = useTranslation('dashboardsDepth');
  const [open, setOpen] = useState(false);
  const run = useMutation({
    mutationFn: (format: ExportFormat) =>
      dashboardsDepthApi.export(dashboardId, { format, filters, version, lang: i18n.language.startsWith('es') ? 'es' : 'en' }),
    onSuccess: ({ blob, filename }) => {
      saveBlob(blob, filename);
      setOpen(false);
    },
  });
  return (
    <span className="relative inline-flex items-center gap-1">
      <button type="button" className="btn-secondary inline-flex items-center gap-1.5" aria-haspopup="menu" aria-expanded={open} disabled={run.isPending} onClick={() => setOpen((o) => !o)}>
        <Download className="h-4 w-4" aria-hidden />
        {run.isPending ? t('export.working') : t('export.button')}
      </button>
      <HelpTip id="bidash.exportMenu" />
      {open ? (
        <div role="menu" aria-label={t('export.button')} className="absolute right-0 top-full z-20 mt-1 min-w-[10rem] rounded-lg border border-ink-200 bg-white p-1 shadow-soft-2 dark:border-ink-700 dark:bg-ink-900" onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}>
          {(['png', 'pdf'] as const).map((f) => (
            <button key={f} type="button" role="menuitem" className="block w-full rounded px-3 py-1.5 text-left text-sm hover:bg-ink-100 dark:hover:bg-ink-800" onClick={() => run.mutate(f)}>
              {t(`export.${f}`)}
            </button>
          ))}
          <p className="px-3 py-1 text-xs text-ink-500">{t('export.hint')}</p>
        </div>
      ) : null}
      {run.isError ? (
        <span role="alert" className="absolute right-0 top-full z-30 mt-1 w-72 rounded-lg bg-danger-50 p-2 text-xs text-danger-700 dark:bg-danger-500/15 dark:text-danger-400">
          {errorMessage(run.error)}
        </span>
      ) : null}
    </span>
  );
}
