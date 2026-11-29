/**
 * "Share": makes a public, read-only link to a snapshot of a run's results.
 * The dialog has the privacy options (defaults: column names on, dataset name
 * off, one model's charts), the expiry, the new link (shown once, with Copy)
 * and the run's active links with a "Turn off" button each.
 */
import { useId, useState } from 'react';
import { Link2, Loader2, Share2, Trash2 } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { sharesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ShareCreateBody, ShareCreated, ShareLink } from '@/api/types';
import { CopyField } from '@/components/deploy/CopyField';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';

type Expiry = 'd7' | 'd30' | 'd90' | 'never';
const EXPIRY_DAYS: Record<Expiry, ShareCreateBody['expires_in_days']> = {
  d7: 7,
  d30: 30,
  d90: 90,
  never: null,
};

export function shareUrl(path: string): string {
  return `${window.location.origin}${path}`;
}

function OptionRow({
  label,
  note,
  checked,
  onChange,
}: {
  label: string;
  note: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-start justify-between gap-3 py-2">
      <div className="min-w-0">
        <label htmlFor={id} className="block text-[13.5px] font-medium text-ink-900 dark:text-ink-50">
          {label}
        </label>
        <p className="text-[12.5px] text-ink-500 dark:text-ink-400">{note}</p>
      </div>
      <span id={id} className="mt-0.5">
        <Switch checked={checked} onChange={onChange} aria-label={label} />
      </span>
    </div>
  );
}

function dateOf(iso: string | null): string {
  return iso ? new Date(iso).toLocaleDateString() : '';
}

function ActiveLinks({ runId, links }: { runId: string; links: ShareLink[] }) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const [notice, setNotice] = useState<string | null>(null);
  const revoke = useMutation({
    mutationFn: (id: string) => sharesApi.revoke(id),
    onSuccess: () => {
      setNotice(t('share.revoked'));
      void qc.invalidateQueries({ queryKey: ['run-shares', runId] });
    },
  });
  if (links.length === 0) {
    return <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('share.none')}</p>;
  }
  return (
    <div>
      <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
        {links.map((l) => {
          const kept = [
            l.show_column_names ? t('share.withColumns') : null,
            l.show_dataset_name ? t('share.withDataset') : null,
            l.include_all_models ? t('share.withAll') : null,
          ].filter(Boolean);
          return (
            <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <div className="min-w-0 text-[13px]">
                <div className="flex items-center gap-1.5 font-medium text-ink-900 dark:text-ink-50">
                  <Link2 aria-hidden className="h-3.5 w-3.5 shrink-0" />
                  {t('share.madeOn', { date: dateOf(l.created_at) })}
                </div>
                <div className="text-[12.5px] text-ink-500 dark:text-ink-400">
                  {l.expires_at ? t('share.until', { date: dateOf(l.expires_at) }) : t('share.never')}
                  {kept.length ? ` · ${kept.join(', ')}` : ''}
                </div>
              </div>
              <Button
                variant="secondary"
                icon={Trash2}
                disabled={revoke.isPending}
                aria-label={t('share.revokeAria', { date: dateOf(l.created_at) })}
                onClick={() => revoke.mutate(l.id)}
              >
                {t('share.revoke')}
              </Button>
            </li>
          );
        })}
      </ul>
      {notice && (
        <p role="status" className="mt-2 text-[12.5px] text-emerald-700 dark:text-emerald-400">
          {notice}
        </p>
      )}
      {revoke.error && (
        <p role="alert" className="mt-2 text-[12.5px] text-red-600 dark:text-red-400">
          {errorMessage(revoke.error)}
        </p>
      )}
    </div>
  );
}

export function ShareDialog({ runId, open, onClose }: { runId: string; open: boolean; onClose: () => void }) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const [columnNames, setColumnNames] = useState(true);
  const [datasetName, setDatasetName] = useState(false);
  const [allModels, setAllModels] = useState(false);
  const [expiry, setExpiry] = useState<Expiry>('d30');
  const [created, setCreated] = useState<ShareCreated | null>(null);
  const expiryId = useId();

  const links = useQuery({
    queryKey: ['run-shares', runId],
    queryFn: () => sharesApi.listForRun(runId),
    enabled: open,
  });
  const create = useMutation({
    mutationFn: () =>
      sharesApi.create(runId, {
        show_column_names: columnNames,
        show_dataset_name: datasetName,
        include_all_models: allModels,
        expires_in_days: EXPIRY_DAYS[expiry],
      }),
    onSuccess: (made) => {
      setCreated(made);
      void qc.invalidateQueries({ queryKey: ['run-shares', runId] });
    },
  });
  const disabled = links.data?.sharing_enabled === false;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="md"
      title={
        <span className="inline-flex items-center gap-1.5">
          {t('share.title')}
          <HelpTip id="runs.publicLink" />
        </span>
      }
      description={t('share.intro')}
      footer={
        <Button variant="secondary" onClick={onClose}>
          {t('share.done')}
        </Button>
      }
    >
      <div className="space-y-5">
        {disabled && (
          <p role="alert" className="rounded-lg bg-amber-50 px-3 py-2 text-[13px] text-amber-900 dark:bg-amber-950 dark:text-amber-200">
            {t('share.disabled')}
          </p>
        )}
        {created ? (
          <div className="space-y-3">
            <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('share.created')}</h3>
            <CopyField label={t('share.linkLabel')} value={shareUrl(created.path)} />
            <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('share.createdNote')}</p>
            <p className="text-[12.5px] text-ink-500 dark:text-ink-400">
              {created.charts > 0 ? t('share.chartsDrawn', { count: created.charts }) : t('share.noCharts')}
            </p>
            <Button variant="secondary" onClick={() => setCreated(null)}>
              {t('share.another')}
            </Button>
          </div>
        ) : (
          <div>
            <p className="mb-1 text-[12px] font-medium uppercase tracking-wide text-ink-500 dark:text-ink-400">
              {t('share.options')}
            </p>
            <p className="mb-2 text-[12.5px] text-ink-500 dark:text-ink-400">{t('share.includes')}</p>
            <div className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
              <OptionRow
                label={t('share.columnNames')}
                note={t('share.columnNamesNote')}
                checked={columnNames}
                onChange={setColumnNames}
              />
              <OptionRow
                label={t('share.datasetName')}
                note={t('share.datasetNameNote')}
                checked={datasetName}
                onChange={setDatasetName}
              />
              <OptionRow
                label={t('share.allModels')}
                note={t('share.allModelsNote')}
                checked={allModels}
                onChange={setAllModels}
              />
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <label htmlFor={expiryId} className="text-[13px] font-medium text-ink-800 dark:text-ink-100">
                {t('share.expiry')}
              </label>
              <select
                id={expiryId}
                value={expiry}
                onChange={(e) => setExpiry(e.target.value as Expiry)}
                className="rounded-lg border border-ink-200 bg-white px-2 py-1.5 text-[13px] text-ink-800 focus:border-accent-500 focus:outline-none focus:ring-1 focus:ring-accent-500 dark:border-ink-700 dark:bg-ink-900 dark:text-ink-100"
              >
                <option value="d7">{t('share.expiry7')}</option>
                <option value="d30">{t('share.expiry30')}</option>
                <option value="d90">{t('share.expiry90')}</option>
                <option value="never">{t('share.expiryNever')}</option>
              </select>
            </div>
            <div className="mt-4 flex flex-wrap items-center gap-3">
              <Button
                variant="primary"
                icon={create.isPending ? Loader2 : Link2}
                disabled={create.isPending || disabled}
                onClick={() => create.mutate()}
              >
                {create.isPending ? t('share.creating') : t('share.create')}
              </Button>
            </div>
            {create.error && (
              <p role="alert" className="mt-2 text-[12.5px] text-red-600 dark:text-red-400">
                {errorMessage(create.error)}
              </p>
            )}
          </div>
        )}
        <div>
          <h3 className="mb-1 text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('share.active')}</h3>
          {links.isError ? (
            <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
              {t('share.loadFailed')}
            </p>
          ) : (
            <ActiveLinks runId={runId} links={links.data?.items ?? []} />
          )}
        </div>
      </div>
    </Dialog>
  );
}

export function ShareButton({ runId }: { runId: string }) {
  const { t } = useTranslation('runs');
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="secondary" icon={Share2} aria-label={t('share.aria')} onClick={() => setOpen(true)}>
        {t('share.button')}
      </Button>
      {open && <ShareDialog runId={runId} open onClose={() => setOpen(false)} />}
    </>
  );
}
