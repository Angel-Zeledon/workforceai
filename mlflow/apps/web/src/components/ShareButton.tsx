/**
 * "Share": makes a public, read-only link to a snapshot of a run's results.
 *
 * Two steps: the options (privacy defaults: column names on, dataset name and
 * class labels off, one model's charts), then a review that lists exactly what
 * the link will publish. Creating returns at once; the charts are drawn in the
 * background, so the dialog follows the link's status. The new link is shown
 * once, with Copy; the run's active links have a "Turn off" button each.
 */
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useId, useState, type ReactNode } from 'react';
import { Link2, Loader2, Share2, Trash2 } from 'lucide-react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { sharesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { ShareCreateBody, ShareCreated, ShareLink, SharePreview } from '@/api/types';
import { CopyField } from '@/components/deploy/CopyField';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { HelpTip, type HelpId } from '@/components/ui/HelpTip';
import { Switch } from '@/components/ui/Switch';
import { useConfirmAction } from '@/components/useConfirmAction';

type Expiry = 'd7' | 'd30' | 'd90' | 'never';
const EXPIRY_DAYS: Record<Expiry, ShareCreateBody['expires_in_days']> = {
  d7: 7,
  d30: 30,
  d90: 90,
  never: null,
};

function OptionRow({
  label,
  help,
  note,
  checked,
  onChange,
}: {
  help: HelpId;
  label: string;
  note: string;
  checked: boolean;
  onChange: (v: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-start justify-between gap-3 py-2">
      <div className="min-w-0">
        <div className="flex items-center gap-1">
          <label htmlFor={id} className="block text-[13.5px] font-medium text-ink-900 dark:text-ink-50">
            {label}
          </label>
          <HelpTip id={help} />
        </div>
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
  const { ask, dialog } = useConfirmAction();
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
    <>
      {dialog}
    <div>
      <ul className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
        {links.map((l) => {
          const kept = [
            l.show_column_names ? t('share.withColumns') : null,
            l.show_dataset_name ? t('share.withDataset') : null,
            l.show_class_labels ? t('share.withClasses') : null,
            l.include_all_models ? t('share.withAll') : null,
            l.status === 'rendering' ? t('share.statusRendering') : null,
            l.status === 'failed' ? t('share.failed') : null,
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
                onClick={() => ask({ kind: 'revoke', onConfirm: () => revoke.mutate(l.id) })}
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
    </>
  );
}

function ReviewRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="py-1.5">
      <dt className="text-[12px] font-medium text-ink-500 dark:text-ink-400">{label}</dt>
      <dd className="text-[13px] text-ink-900 dark:text-ink-50">{children}</dd>
    </div>
  );
}

/** Everything the link will publish, in plain words. */
function Review({ p }: { p: SharePreview }) {
  const { t } = useTranslation('runs');
  const yes = t('share.yes');
  const no = t('share.no');
  const chartName = (kind: string) => t(`share.chart.${kind}` as 'share.chart.roc_curve', { defaultValue: kind });
  return (
    <div>
      <h3 className="text-[14px] font-semibold text-ink-900 dark:text-ink-50">{t('share.reviewTitle')}</h3>
      <p className="mb-1 text-[12.5px] text-ink-500 dark:text-ink-400">{t('share.reviewNote')}</p>
      <dl className="divide-y divide-[#f1f1f3] dark:divide-ink-800" data-i18n-ignore>
        <ReviewRow label={t('share.pPipeline')}>{p.pipeline_name}</ReviewRow>
        <ReviewRow label={t('share.pTask')}>{p.task}</ReviewRow>
        <ReviewRow label={t('share.pSize')}>{p.dataset.rows && p.dataset.columns ? yes : no}</ReviewRow>
        <ReviewRow label={t('share.pTarget')}>{p.dataset.target ? yes : no}</ReviewRow>
        <ReviewRow label={t('share.pDatasetName')}>{p.dataset.name ?? no}</ReviewRow>
        <ReviewRow label={t('share.pColumns')}>{p.column_names ? yes : no}</ReviewRow>
        <ReviewRow label={t('share.pClasses')}>{p.class_labels ? yes : no}</ReviewRow>
        <ReviewRow label={t('share.pSteps')}>{p.steps.length ? p.steps.join(', ') : t('share.none2')}</ReviewRow>
        <ReviewRow label={t('share.pModels')}>{p.models.join(', ')}</ReviewRow>
        <ReviewRow label={t('share.pRecipes')}>{p.recipes.length ? p.recipes.join(', ') : t('share.none2')}</ReviewRow>
        <ReviewRow label={t('share.pMetrics')}>{p.metrics.length ? p.metrics.join(', ') : t('share.none2')}</ReviewRow>
        <ReviewRow label={t('share.pCharts')}>
          {p.charts.length ? (
            <ul className="list-disc pl-4">
              {p.charts.map((c, i) => (
                <li key={`${c.kind}-${i}`}>
                  {c.model
                    ? t('share.chartOf', { chart: chartName(c.kind), model: c.model })
                    : chartName(c.kind)}
                </li>
              ))}
            </ul>
          ) : (
            t('share.none2')
          )}
        </ReviewRow>
      </dl>
    </div>
  );
}

export function ShareDialog({ runId, open, onClose }: { runId: string; open: boolean; onClose: () => void }) {
  const { t } = useTranslation('runs');
  const qc = useQueryClient();
  const [columnNames, setColumnNames] = useState(true);
  const [datasetName, setDatasetName] = useState(false);
  const [classLabels, setClassLabels] = useState(false);
  const [allModels, setAllModels] = useState(false);
  const [expiry, setExpiry] = useState<Expiry>('d30');
  const [preview, setPreview] = useState<SharePreview | null>(null);
  const [created, setCreated] = useState<ShareCreated | null>(null);
  const expiryId = useId();

  const options = {
    show_column_names: columnNames,
    show_dataset_name: datasetName,
    show_class_labels: classLabels,
    include_all_models: allModels,
  };
  const links = useQuery({
    queryKey: ['run-shares', runId],
    queryFn: () => sharesApi.listForRun(runId),
    enabled: open,
    // While a link's charts are being drawn, look again every few seconds.
    refetchInterval: (q) => (q.state.data?.items.some((l) => l.status === 'rendering') ? 4000 : false),
  });
  const review = useMutation({
    mutationFn: () => sharesApi.preview(runId, options),
    onSuccess: setPreview,
  });
  const create = useMutation({
    mutationFn: () => sharesApi.create(runId, { ...options, expires_in_days: EXPIRY_DAYS[expiry] }),
    onSuccess: (made) => {
      setCreated(made);
      setPreview(null);
      void qc.invalidateQueries({ queryKey: ['run-shares', runId] });
    },
  });
  const disabled = links.data?.sharing_enabled === false;
  const mine = created ? links.data?.items.find((l) => l.id === created.id) : undefined;
  const shown = created?.url ?? '';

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
            <CopyField label={t('share.linkLabel')} value={shown} />
            <p className="text-[12.5px] text-ink-600 dark:text-ink-300">{t('share.createdNote')}</p>
            <p role="status" className="text-[12.5px] text-ink-500 dark:text-ink-400">
              {mine?.status === 'ready'
                ? t('share.chartsDrawn', { count: mine.charts })
                : mine?.status === 'failed'
                  ? t('share.failed')
                  : t('share.preparing')}
            </p>
            <Button
              variant="secondary"
              onClick={() => {
                setCreated(null);
                setPreview(null);
              }}
            >
              {t('share.another')}
            </Button>
          </div>
        ) : preview ? (
          <div className="space-y-3">
            <Review p={preview} />
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="secondary" onClick={() => setPreview(null)}>
                {t('share.back')}
              </Button>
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
              <p role="alert" className="text-[12.5px] text-red-600 dark:text-red-400">
                {errorMessage(create.error)}
              </p>
            )}
          </div>
        ) : (
          <div>
            <p className="mb-1 text-[12px] font-medium uppercase tracking-wide text-ink-500 dark:text-ink-400">
              {t('share.options')}
            </p>
            <div className="divide-y divide-[#f1f1f3] dark:divide-ink-800">
              <OptionRow
                label={t('share.columnNames')}
                help="runs.shColumnNames"
                note={t('share.columnNamesNote')}
                checked={columnNames}
                onChange={setColumnNames}
              />
              <OptionRow
                label={t('share.classLabels')}
                help="runs.shClassLabels"
                note={t('share.classLabelsNote')}
                checked={classLabels}
                onChange={setClassLabels}
              />
              <OptionRow
                label={t('share.datasetName')}
                help="runs.shDatasetName"
                note={t('share.datasetNameNote')}
                checked={datasetName}
                onChange={setDatasetName}
              />
              <OptionRow
                label={t('share.allModels')}
                help="runs.shAllModels"
                note={t('share.allModelsNote')}
                checked={allModels}
                onChange={setAllModels}
              />
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <HelpLabel htmlFor={expiryId} help="runs.shExpiry">
                {t('share.expiry')}
              </HelpLabel>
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
            <div className="mt-4">
              <Button
                variant="primary"
                icon={review.isPending ? Loader2 : Link2}
                disabled={review.isPending || disabled}
                onClick={() => review.mutate()}
              >
                {review.isPending ? t('share.reviewing') : t('share.review')}
              </Button>
            </div>
            {review.error && (
              <p role="alert" className="mt-2 text-[12.5px] text-red-600 dark:text-red-400">
                {errorMessage(review.error)}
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
