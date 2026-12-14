/** Workspace "Recommender" tab: the list of recommenders and the form that builds one. */

import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/ui/HelpLabel';
import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Sparkles } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { dataSourcesApi, recommendersApi } from '@/api/endpoints';
import type { DataSource } from '@/api/types';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { EmptyState } from '@/components/ui/EmptyState';
import { RetryErrorCard } from '@/components/ui/RetryErrorCard';
import { Select } from '@/components/ui/Select';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { guessColumns } from './recsysGuess';
import { RecommenderCard } from './RecommenderCard';
import type { Recommender, RecsysMethod } from './recsysTypes';

const FILE_KINDS = new Set(['csv_upload', 'excel_upload', 'parquet_upload']);

function columnsOf(ds: DataSource | undefined): string[] {
  const cols = ds?.config?.columns;
  return Array.isArray(cols) ? cols.filter((c): c is string => typeof c === 'string') : [];
}

export function RecommendersBody({ wsId }: { wsId: string }) {
  const { t } = useTranslation('deploy');
  const qc = useQueryClient();
  const { canWrite } = useWorkspaceAccess(wsId);
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState<Recommender | null>(null);

  const [name, setName] = useState('');
  const [sourceId, setSourceId] = useState('');
  const [user, setUser] = useState('');
  const [item, setItem] = useState('');
  const [value, setValue] = useState('');
  const [time, setTime] = useState('');
  const [method, setMethod] = useState<RecsysMethod>('auto');

  const list = useQuery({
    queryKey: ['recommenders', wsId],
    queryFn: () => recommendersApi.list(wsId),
    enabled: !!wsId,
  });
  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!wsId && open,
  });
  const tables = useMemo(() => (sources.data ?? []).filter((d) => FILE_KINDS.has(d.kind)), [sources.data]);
  const source = tables.find((d) => d.id === sourceId);
  const columns = columnsOf(source);

  const pickSource = (id: string) => {
    setSourceId(id);
    const g = guessColumns(columnsOf(tables.find((d) => d.id === id)));
    setUser(g.user);
    setItem(g.item);
    setValue(g.value);
    setTime(g.time);
  };

  const create = useMutation({
    mutationFn: () =>
      recommendersApi.create(wsId, {
        name: name.trim(),
        data_source_id: sourceId,
        user_column: user,
        item_column: item,
        value_column: value || null,
        time_column: time || null,
        method,
      }),
    onSuccess: () => {
      setOpen(false);
      setName('');
      void qc.invalidateQueries({ queryKey: ['recommenders', wsId] });
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => recommendersApi.remove(id),
    onSuccess: () => {
      setTarget(null);
      void qc.invalidateQueries({ queryKey: ['recommenders', wsId] });
    },
  });

  const colOptions = (optional: boolean) => [
    { value: '', label: optional ? t('recsys.form.none') : t('recsys.form.choose') },
    ...columns.map((c) => ({ value: c, label: c })),
  ];
  const ready = !!name.trim() && !!sourceId && !!user && !!item && user !== item && !create.isPending;
  const openForm = () => {
    create.reset();
    setOpen(true);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{t('recsys.title')}</h2>
          <p className="max-w-2xl text-[12.5px] text-ink-500">{t('recsys.intro')}</p>
        </div>
        {canWrite && (list.data?.length ?? 0) > 0 && (
          <Button variant="primary" icon={Sparkles} onClick={openForm}>
            {t('recsys.build')}
          </Button>
        )}
      </div>

      {list.isLoading && <p className="hint">{t('states.loading', { ns: 'common' })}</p>}
      {list.error && !list.data && (
        <RetryErrorCard title={t('recsys.loadError')} error={list.error} onRetry={() => void list.refetch()} />
      )}
      {list.data && list.data.length === 0 && (
        <EmptyState
          icon={Sparkles}
          title={t('recsys.emptyTitle')}
          description={t('recsys.emptyBody')}
          action={canWrite ? { label: t('recsys.emptyAction'), onClick: openForm } : undefined}
        />
      )}
      {list.data?.map((rec) => (
        <RecommenderCard key={rec.id} rec={rec} canWrite={canWrite} onDelete={setTarget} />
      ))}

      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        title={t('recsys.form.title')}
        footer={
          <div className="flex justify-end gap-2">
            <Button onClick={() => setOpen(false)}>{t('actions.cancel', { ns: 'common' })}</Button>
            <Button variant="primary" disabled={!ready} onClick={() => create.mutate()}>
              {create.isPending ? t('recsys.form.building') : t('recsys.form.submit')}
            </Button>
          </div>
        }
      >
        <div className="space-y-3">
          <HelpLabel help="deploy.recName" label={t('recsys.form.name')} className="block space-y-1 text-[12.5px] font-medium">
            <input
              className="input mt-1 w-full"
              value={name}
              maxLength={120}
              placeholder={t('recsys.form.namePlaceholder')}
              onChange={(e) => setName(e.target.value)}
            />
          </HelpLabel>
          {sources.data && tables.length === 0 ? (
            <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('recsys.noTables')}</p>
          ) : (
            <>
              <div className="space-y-1">
                <div className="flex items-center gap-1">
                  <label className="block text-[12.5px] font-medium" htmlFor="rec-source">
                  {t('recsys.form.source')}
                </label>
                  <HelpTip id="deploy.recSource" />
                </div>
                <Select
                  id="rec-source"
                  value={sourceId}
                  onChange={pickSource}
                  options={[
                    { value: '', label: t('recsys.form.choose') },
                    ...tables.map((d) => ({ value: d.id, label: d.name })),
                  ]}
                />
              </div>
              {source && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1">
                    <div className="flex items-center gap-1">
                      <label className="block text-[12.5px] font-medium" htmlFor="rec-user">
                      {t('recsys.form.customer')}
                    </label>
                      <HelpTip id="deploy.recUserCol" />
                    </div>
                    <Select id="rec-user" value={user} onChange={setUser} options={colOptions(false)} />
                  </div>
                  <div className="space-y-1">
                    <div className="flex items-center gap-1">
                      <label className="block text-[12.5px] font-medium" htmlFor="rec-item">
                      {t('recsys.form.product')}
                    </label>
                      <HelpTip id="deploy.recItemCol" />
                    </div>
                    <Select id="rec-item" value={item} onChange={setItem} options={colOptions(false)} />
                  </div>
                  <div className="space-y-1">
                    <div className="flex items-center gap-1">
                      <label className="block text-[12.5px] font-medium" htmlFor="rec-value">
                      {t('recsys.form.quantity')}
                    </label>
                      <HelpTip id="deploy.recValueCol" />
                    </div>
                    <Select id="rec-value" value={value} onChange={setValue} options={colOptions(true)} />
                  </div>
                  <div className="space-y-1">
                    <div className="flex items-center gap-1">
                      <label className="block text-[12.5px] font-medium" htmlFor="rec-time">
                      {t('recsys.form.date')}
                    </label>
                      <HelpTip id="deploy.recTimeCol" />
                    </div>
                    <Select id="rec-time" value={time} onChange={setTime} options={colOptions(true)} />
                  </div>
                </div>
              )}
              {source && <p className="text-[12px] text-ink-500">{t('recsys.form.dateHint')}</p>}
              <details className="text-[12.5px]">
                <summary className="cursor-pointer font-medium text-ink-700 dark:text-ink-200">
                  {t('recsys.form.more')}
                </summary>
                <div className="mt-2 space-y-1">
                  <div className="flex items-center gap-1">
                    <label className="block font-medium" htmlFor="rec-method">
                    {t('recsys.form.method')}
                  </label>
                    <HelpTip id="deploy.recMethod" />
                  </div>
                  <Select
                    id="rec-method"
                    value={method}
                    onChange={(v) => setMethod(v as RecsysMethod)}
                    options={[
                      { value: 'auto', label: t('recsys.form.methodAuto') },
                      { value: 'als', label: t('recsys.form.methodAls') },
                      { value: 'svd', label: t('recsys.form.methodSvd') },
                    ]}
                  />
                </div>
              </details>
            </>
          )}
          {create.isPending && (
            <p role="status" className="text-[12.5px] text-ink-500">
              {t('recsys.form.building')}
            </p>
          )}
          {create.error && (
            <p role="alert" className="text-xs text-danger-700 dark:text-danger-400">
              {errorMessage(create.error)}
            </p>
          )}
        </div>
      </Dialog>

      <ConfirmDialog
        open={target !== null}
        title={t('recsys.delete.title')}
        body={t('recsys.delete.body', { name: target?.name ?? '' })}
        confirmLabel={t('actions.delete', { ns: 'common' })}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => target && remove.mutate(target.id)}
        onClose={() => setTarget(null)}
      />
    </div>
  );
}
