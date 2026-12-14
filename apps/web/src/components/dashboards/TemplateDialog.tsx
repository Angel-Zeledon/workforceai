/** "New from template": pick a built-in or saved template, a data source, map each slot to a column, and create. */
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dashboardsDepthApi } from '@/api/dashboardsDepth';
import { askDataApi, dataSourcesApi } from '@/api/endpoints';
import type { DashboardDetail, DashboardTemplate } from '@/api/dashboardTypes';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { Dialog } from '@/components/Dialog';
import { columnsForSlot, missingSlots, pick, pruneMapping } from '@/components/dashboards/depth.helpers';
import { HelpTip } from '@/components/ui/HelpTip';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { Select } from '@/components/ui/Select';

export function TemplateDialog({
  open,
  workspaceId,
  canWrite,
  onClose,
  onCreated,
}: {
  open: boolean;
  workspaceId: string;
  canWrite: boolean;
  onClose: () => void;
  onCreated: (d: DashboardDetail) => void;
}) {
  const { t, i18n } = useTranslation('dashboardsDepth');
  const { t: tc } = useTranslation('common');
  const qc = useQueryClient();
  const [templateId, setTemplateId] = useState('');
  const [dsId, setDsId] = useState('');
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [title, setTitle] = useState('');
  const [toDelete, setToDelete] = useState<DashboardTemplate | null>(null);

  const list = useQuery({ queryKey: ['dashboard-templates', workspaceId], queryFn: () => dashboardsDepthApi.templates.list(workspaceId), enabled: open });
  const sources = useQuery({ queryKey: ['data-sources', workspaceId], queryFn: () => dataSourcesApi.list(workspaceId), enabled: open });
  const schema = useQuery({ queryKey: ['ask-schema', dsId], queryFn: () => askDataApi.schema(dsId), enabled: open && !!dsId });
  const columns = useMemo(() => schema.data?.columns ?? [], [schema.data]);
  const template = list.data?.items.find((x) => x.id === templateId) ?? null;

  useEffect(() => {
    if (!open) {
      setTemplateId('');
      setDsId('');
      setMapping({});
      setTitle('');
    }
  }, [open]);
  // A new data source keeps the choices whose column it also has.
  useEffect(() => {
    if (schema.data) setMapping((m) => pruneMapping(m, schema.data.columns));
  }, [schema.data]);

  const missing = template ? missingSlots(template.slots, mapping) : [];
  const ready = !!template && !!dsId && missing.length === 0 && !!title.trim();
  const create = useMutation({
    mutationFn: () => dashboardsDepthApi.templates.create(workspaceId, { template_id: templateId, data_source_id: dsId, mapping, title: title.trim() }),
    onSuccess: (d) => {
      void qc.invalidateQueries({ queryKey: ['dashboards', workspaceId] });
      onCreated(d);
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => dashboardsDepthApi.templates.remove(workspaceId, id),
    onSuccess: (_r, id) => {
      void qc.invalidateQueries({ queryKey: ['dashboard-templates', workspaceId] });
      if (templateId === id) setTemplateId('');
      setToDelete(null);
    },
  });

  const items = list.data?.items ?? [];
  const saved = items.filter((x) => !x.builtin).length;

  return (
    <>
    <Dialog
      open={open}
      onClose={onClose}
      size="xl"
      title={t('templates.title')}
      footer={
        <div className="flex w-full items-center justify-between gap-2">
          <p className="text-xs text-ink-500" role="status">
            {template && missing.length ? t('templates.missing', { slots: missing.map((k) => pick(template.slots.find((s) => s.key === k)?.label, i18n.language) || k).join(', ') }) : ''}
          </p>
          <div className="flex gap-2">
            <button type="button" className="btn-secondary" onClick={onClose}>
              {tc('actions.cancel')}
            </button>
            <button type="button" className="btn-primary" disabled={!ready || create.isPending} onClick={() => create.mutate()}>
              {create.isPending ? t('templates.creating') : t('templates.create')}
            </button>
          </div>
        </div>
      }
    >
      <div className="space-y-5">
        <section aria-label={t('templates.gallery')}>
          <h3 className="mb-2 flex items-center gap-1 text-sm font-medium">
            {t('templates.gallery')}
            <HelpTip id="bidash.templates" />
          </h3>
          {list.isLoading ? <p className="text-sm text-ink-500">{tc('states.loading')}</p> : null}
          {list.isError ? (
            <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
              {errorMessage(list.error)}
            </p>
          ) : null}
          <ul role="radiogroup" aria-label={t('templates.gallery')} className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {items.map((x) => {
              const on = x.id === templateId;
              const name = pick(x.name, i18n.language);
              return (
                <li key={x.id} className={`rounded-xl border p-3 ${on ? 'border-accent-500 ring-1 ring-accent-500' : 'border-ink-200 dark:border-ink-700'}`}>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={on}
                    className="block w-full text-left"
                    onClick={() => {
                      setTemplateId(x.id);
                      setMapping({});
                      setTitle(name);
                    }}
                  >
                    <span className="block text-sm font-medium">{name}</span>
                    <span className="mt-0.5 block text-xs text-ink-500">{pick(x.description, i18n.language)}</span>
                    <span className="mt-1 block text-xs text-ink-400">
                      {x.builtin ? t('templates.builtin') : t('templates.saved')} · {t('templates.slotCount', { count: x.slots.length })}
                    </span>
                  </button>
                  {!x.builtin && canWrite ? (
                    <button type="button" className="btn-secondary mt-2" aria-label={`${t('templates.delete')}: ${name}`} onClick={() => setToDelete(x)}>
                      {t('templates.delete')}
                    </button>
                  ) : null}
                </li>
              );
            })}
          </ul>
          {list.data?.max_templates != null ? <p className="mt-2 text-xs text-ink-500">{t('templates.limit', { used: saved, max: list.data.max_templates })}</p> : null}
        </section>

        {template ? (
          <section aria-label={t('templates.mapTitle')} className="space-y-3">
            <h3 className="text-sm font-medium">{t('templates.mapTitle')}</h3>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <HelpLabel htmlFor="tp-title" help="bidash.templateTitle">
                  {t('templates.dashboardTitle')}
                </HelpLabel>
                <input id="tp-title" className="input w-full" maxLength={120} value={title} onChange={(e) => setTitle(e.target.value)} />
              </div>
              <div>
                <HelpLabel htmlFor="tp-source" help="bidash.templateSource">
                  {t('templates.source')}
                </HelpLabel>
                <Select
                  id="tp-source"
                  value={dsId}
                  onChange={(v) => setDsId(v)}
                  options={[{ value: '', label: t('templates.pickSource') }, ...(sources.data ?? []).map((s) => ({ value: s.id, label: s.name }))]}
                />
              </div>
            </div>
            {dsId ? (
              <div className="grid gap-3 sm:grid-cols-2">
                {template.slots.map((s) => {
                  const options = columnsForSlot(columns, s);
                  return (
                    <div key={s.key}>
                      <HelpLabel htmlFor={`tp-slot-${s.key}`} help="bidash.templateSlot">
                        {pick(s.label, i18n.language) || s.key}
                      </HelpLabel>
                      <Select
                        id={`tp-slot-${s.key}`}
                        value={mapping[s.key] ?? ''}
                        onChange={(v) => setMapping((m) => ({ ...m, [s.key]: v }))}
                        options={[{ value: '', label: t('templates.pickColumn') }, ...options.map((c) => ({ value: c.name, label: `${c.name} (${t(`templates.kinds.${c.kind}`)})` }))]}
                      />
                      <p className="mt-0.5 text-xs text-ink-500">{t('templates.slotKinds', { kinds: s.kinds.map((k) => t(`templates.kinds.${k}` as 'templates.kinds.numeric')).join(', ') })}</p>
                      {schema.isSuccess && options.length === 0 ? <p className="text-xs text-warn-700 dark:text-warn-400">{t('templates.noColumns')}</p> : null}
                    </div>
                  );
                })}
              </div>
            ) : (
              <p className="text-sm text-ink-500">{t('templates.pickSourceFirst')}</p>
            )}
            {create.isError ? (
              <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
                {errorMessage(create.error)}
              </p>
            ) : null}
          </section>
        ) : null}
      </div>
    </Dialog>
      <ConfirmDialog
        open={toDelete !== null}
        title={t('templates.deleteTitle')}
        body={t('templates.deleteBody', { name: toDelete ? pick(toDelete.name, i18n.language) : '' })}
        confirmLabel={t('templates.delete')}
        pending={remove.isPending}
        error={remove.isError ? errorMessage(remove.error) : undefined}
        onConfirm={() => toDelete && remove.mutate(toDelete.id)}
        onClose={() => setToDelete(null)}
      />
    </>
  );
}
