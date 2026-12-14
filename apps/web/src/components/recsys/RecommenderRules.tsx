/** Business rules of a recommender: buy again, product list (stock), automatic refresh. */

import { useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { RefreshCw, Upload } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { recommendersApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { formatDate, formatInteger } from '@/i18n/format';
import { parseCatalogCsv } from './recsysCatalog';
import type { Recommender } from './recsysTypes';

const MAX_FILE_BYTES = 5 * 1024 * 1024;

function readText(f: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result ?? ''));
    r.onerror = () => reject(r.error);
    r.readAsText(f);
  });
}

type Repeat = 'auto' | 'yes' | 'no';

function repeatOf(rec: Recommender): Repeat {
  if (rec.allow_repeat === null) return 'auto';
  return rec.allow_repeat ? 'yes' : 'no';
}

export function RecommenderRules({ rec, canWrite }: { rec: Recommender; canWrite: boolean }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const file = useRef<HTMLInputElement>(null);
  const [fileNote, setFileNote] = useState<string | null>(null);
  const done = () => void qc.invalidateQueries({ queryKey: ['recommenders', rec.workspace_id] });

  const update = useMutation({
    mutationFn: (body: { allow_repeat?: boolean | null; auto_refresh?: boolean }) =>
      recommendersApi.update(rec.id, body),
    onSuccess: done,
  });
  const refresh = useMutation({ mutationFn: () => recommendersApi.refresh(rec.id), onSuccess: done });
  const upload = useMutation({
    mutationFn: (items: Parameters<typeof recommendersApi.setCatalog>[1]) =>
      recommendersApi.setCatalog(rec.id, items),
    onSuccess: done,
  });
  const clear = useMutation({ mutationFn: () => recommendersApi.removeCatalog(rec.id), onSuccess: done });

  const mode = repeatOf(rec);
  const error = update.error ?? refresh.error ?? upload.error ?? clear.error;

  async function onFile(f: File | undefined) {
    setFileNote(null);
    if (!f) return;
    if (f.size > MAX_FILE_BYTES) {
      setFileNote(t('recsys.rules.catalog.tooBig'));
      return;
    }
    const parsed = parseCatalogCsv(await readText(f));
    if (parsed.items.length === 0) {
      setFileNote(t('recsys.rules.catalog.empty'));
      return;
    }
    upload.mutate(parsed.items);
    if (file.current) file.current.value = '';
  }

  const modes: { id: Repeat; label: string }[] = [
    { id: 'auto', label: t('recsys.rules.repeat.auto') },
    { id: 'yes', label: t('recsys.rules.repeat.yes') },
    { id: 'no', label: t('recsys.rules.repeat.no') },
  ];

  return (
    <section aria-label={t('recsys.rules.title')} className="space-y-4">
      <h4 className="text-[12.5px] font-semibold uppercase tracking-wide text-ink-500">{t('recsys.rules.title')}</h4>

      <div className="space-y-1.5">
        <p className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
          <WithHelp id="deploy.recsysBuyAgain">{t('recsys.rules.repeat.title')}</WithHelp>
        </p>
        <div role="radiogroup" aria-label={t('recsys.rules.repeat.title')} className="flex flex-wrap gap-2">
          {modes.map((m) => (
            <button
              key={m.id}
              type="button"
              role="radio"
              aria-checked={mode === m.id}
              disabled={!canWrite || update.isPending}
              onClick={() => update.mutate({ allow_repeat: m.id === 'auto' ? null : m.id === 'yes' })}
              className={`rounded-lg border px-3 py-1 text-[12.5px] transition-colors disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500 ${
                mode === m.id
                  ? 'border-accent-600 bg-accent-50 text-accent-800 dark:bg-accent-500/15 dark:text-accent-200'
                  : 'border-[#ececef] text-ink-600 dark:border-ink-700 dark:text-ink-300'
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>
        <p className="text-[12px] text-ink-500">
          {rec.repeat.detected ? t('recsys.rules.repeat.detected') : t('recsys.rules.repeat.notDetected')}{' '}
          {rec.repeat.effective ? t('recsys.rules.repeat.nowOn') : t('recsys.rules.repeat.nowOff')}
          {rec.repeat.effective ? ` ${t('recsys.rules.repeat.untested')}` : ''}
        </p>
      </div>

      <div className="space-y-1.5">
        <p className="text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
          <WithHelp id="deploy.recsysCatalogue">{t('recsys.rules.catalog.title')}</WithHelp>
        </p>
        <p className="text-[12.5px] text-ink-600 dark:text-ink-300">
          {rec.catalog
            ? t('recsys.rules.catalog.summary', {
                count: formatInteger(rec.catalog.count),
                hidden: formatInteger(rec.catalog.hidden),
                fresh: formatInteger(rec.catalog.new),
              })
            : t('recsys.rules.catalog.none')}
        </p>
        {canWrite && (
          <div className="flex flex-wrap gap-2">
            <input
              ref={file}
              type="file"
              accept=".csv,.tsv,.txt,text/csv"
              className="sr-only"
              aria-label={t('recsys.rules.catalog.file')}
              onChange={(e) => void onFile(e.target.files?.[0])}
            />
            <Button icon={Upload} disabled={upload.isPending} onClick={() => file.current?.click()}>
              {rec.catalog ? t('recsys.rules.catalog.replace') : t('recsys.rules.catalog.upload')}
            </Button>
            {rec.catalog && (
              <Button variant="ghost" disabled={clear.isPending} onClick={() => clear.mutate()}>
                {t('recsys.rules.catalog.remove')}
              </Button>
            )}
          </div>
        )}
        <p className="text-[12px] text-ink-500">{t('recsys.rules.catalog.format')}</p>
        {fileNote && (
          <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
            {fileNote}
          </p>
        )}
      </div>

      <div className="space-y-1.5">
        <span className="inline-flex items-center gap-1"><label className="flex items-center gap-2 text-[12.5px] font-medium text-ink-800 dark:text-ink-100">
          <Checkbox
            checked={rec.auto_refresh}
            disabled={!canWrite || update.isPending || !rec.data_source_id}
            aria-label={t('recsys.rules.refresh.auto')}
            onChange={(v) => update.mutate({ auto_refresh: v })}
          />
          {t('recsys.rules.refresh.auto')}</label><HelpTip id="deploy.recsysAutoRefresh" /></span>
        <div className="flex flex-wrap items-center gap-2">
          {canWrite && (
            <Button icon={RefreshCw} disabled={refresh.isPending || !rec.data_source_id} onClick={() => refresh.mutate()}>
              {refresh.isPending ? t('recsys.rules.refresh.running') : t('recsys.rules.refresh.now')}
            </Button>
          )}
          {rec.refresh && (
            <span className="text-[12px] text-ink-500">
              {rec.refresh.status === 'ok'
                ? t('recsys.rules.refresh.ok', { date: formatDate(rec.refresh.at) })
                : t('recsys.rules.refresh.failed', { date: formatDate(rec.refresh.at) })}
            </span>
          )}
        </div>
      </div>

      {error && (
        <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
          {errorMessage(error)}
        </p>
      )}
    </section>
  );
}
