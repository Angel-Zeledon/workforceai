/**
 * "New feature view": pick a dataset, say which columns identify the entity and
 * when each value was true, choose the features, and optionally publish them online.
 */
import { useEffect, useMemo, useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { dataSourcesApi, featureStoreApi } from '@/api/endpoints';
import { Dialog } from '@/components/Dialog';
import { Button } from '@/components/ui/Button';
import { Checkbox } from '@/components/ui/Checkbox';
import { WithHelp, HelpTip } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import type { FeatureViewCreated } from './featstoreTypes';
import { LOOKBACK_OPTIONS, SCHEDULE_OPTIONS, parseTags } from './featstoreUi';

const NAME_MAX = 120;

export function CreateFeatureViewDialog({
  open,
  onClose,
  wsId,
  onCreated,
}: {
  open: boolean;
  onClose: () => void;
  wsId: string;
  onCreated: (view: FeatureViewCreated) => void;
}) {
  const { t } = useTranslation('data');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [sourceId, setSourceId] = useState('');
  const [keys, setKeys] = useState<string[]>([]);
  const [timeColumn, setTimeColumn] = useState('');
  const [features, setFeatures] = useState<string[]>([]);
  const [lookback, setLookback] = useState('');
  const [online, setOnline] = useState(true);
  const [schedule, setSchedule] = useState('');
  const [tags, setTags] = useState('');

  const sources = useQuery({
    queryKey: ['data-sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: open && !!wsId,
  });
  const tables = sources.data ?? [];

  const profile = useQuery({
    queryKey: ['data-sources', sourceId, 'profile-for-features'],
    queryFn: () => dataSourcesApi.profile(sourceId, 1),
    enabled: open && !!sourceId,
    staleTime: 60_000,
    retry: false,
  });
  const columns = useMemo(() => profile.data?.columns ?? [], [profile.data]);

  // A new dataset: suggest id-like columns as keys, the first date as the time,
  // and every other column as a feature.
  useEffect(() => {
    if (!columns.length) return;
    const suggestedKeys = columns.filter((c) => c.is_id_like).slice(0, 1).map((c) => c.name);
    const firstDate = columns.find((c) => c.kind === 'datetime')?.name ?? '';
    setKeys(suggestedKeys);
    setTimeColumn(firstDate);
    setFeatures(
      columns.map((c) => c.name).filter((n) => !suggestedKeys.includes(n) && n !== firstDate),
    );
  }, [columns]);

  const create = useMutation({
    mutationFn: () =>
      featureStoreApi.create(wsId, {
        name: name.trim(),
        description: description.trim() || null,
        tags: parseTags(tags),
        data_source_id: sourceId,
        entity_keys: keys,
        timestamp_column: timeColumn || null,
        features: features.map((f) => ({ name: f })),
        ttl_seconds: lookback ? Number(lookback) : null,
        online_enabled: online,
        schedule: online && schedule ? { every_minutes: Number(schedule) } : null,
        materialize: online,
      }),
    onSuccess: (view) => {
      setName('');
      setDescription('');
      setSourceId('');
      setTags('');
      onCreated(view);
    },
  });
  const resetCreate = create.reset;
  useEffect(() => {
    if (open) resetCreate();
  }, [open, resetCreate]);

  const toggle = (list: string[], col: string, on: boolean) =>
    on ? [...list.filter((c) => c !== col), col] : list.filter((c) => c !== col);

  const missing = !name.trim()
    ? t('featureStore.create.needName')
    : !sourceId
      ? t('featureStore.create.needDataset')
      : keys.length === 0
        ? t('featureStore.create.needKeys')
        : features.length === 0
          ? t('featureStore.create.needFeatures')
          : null;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={t('featureStore.create.title')}
      description={t('featureStore.create.body')}
      footer={
        <div className="flex w-full flex-wrap items-center justify-end gap-2">
          {missing ? <span className="mr-auto text-xs text-ink-500">{missing}</span> : null}
          <Button onClick={onClose} data-dialog-close>
            {t('actions.cancel', { ns: 'common' })}
          </Button>
          <Button variant="primary" disabled={!!missing || create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? t('featureStore.create.creating') : t('featureStore.create.submit')}
          </Button>
        </div>
      }
    >
      <div className="space-y-4">
        <div>
          <WithHelp id="data.featureView">
            <label className="field" htmlFor="fv-name">
              {t('featureStore.create.name')}
            </label>
          </WithHelp>
          <input
            id="fv-name"
            className="input"
            value={name}
            maxLength={NAME_MAX}
            placeholder={t('featureStore.create.namePlaceholder')}
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="fv-description">
            {t('featureStore.create.description')}
          </label>
            <HelpTip id="data.fsDescription" />
          </div>
          <textarea
            id="fv-description"
            className="input min-h-[60px]"
            value={description}
            maxLength={4000}
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label className="field" htmlFor="fv-dataset">
            {t('featureStore.create.dataset')}
          </label>
            <HelpTip id="data.fsSource" />
          </div>
          <Select
            id="fv-dataset"
            value={sourceId}
            onChange={setSourceId}
            options={[
              { value: '', label: t('featureStore.create.pickDataset') },
              ...tables.map((d) => ({ value: d.id, label: d.name })),
            ]}
          />
        </div>

        {sourceId && profile.isLoading ? (
          <p className="text-xs text-ink-500">{t('featureStore.create.loadingColumns')}</p>
        ) : null}
        {profile.isError ? <p className="error">{errorMessage(profile.error)}</p> : null}

        {columns.length > 0 ? (
          <>
            <fieldset>
              <legend className="field">
                <WithHelp id="data.entityKey">{t('featureStore.create.entityKeys')}</WithHelp>
              </legend>
              <p className="mb-1.5 text-xs text-ink-500">{t('featureStore.create.entityKeysHint')}</p>
              <ColumnChecklist
                columns={columns.map((c) => c.name).filter((n) => n !== timeColumn)}
                checked={keys}
                onToggle={(col, on) => {
                  setKeys((k) => toggle(k, col, on));
                  if (on) setFeatures((f) => f.filter((x) => x !== col));
                }}
              />
            </fieldset>
            <div>
              <WithHelp id="data.eventTime">
                <label className="field" htmlFor="fv-time">
                  {t('featureStore.create.time')}
                </label>
              </WithHelp>
              <Select
                id="fv-time"
                value={timeColumn}
                onChange={(v) => {
                  setTimeColumn(v);
                  setKeys((k) => k.filter((x) => x !== v));
                  setFeatures((f) => f.filter((x) => x !== v));
                }}
                options={[
                  { value: '', label: t('featureStore.create.noTime') },
                  ...columns.map((c) => ({ value: c.name, label: c.name })),
                ]}
              />
            </div>
            <fieldset>
              <legend className="field">{t('featureStore.create.features')}</legend>
              <ColumnChecklist
                columns={columns.map((c) => c.name).filter((n) => !keys.includes(n) && n !== timeColumn)}
                checked={features}
                onToggle={(col, on) => setFeatures((f) => toggle(f, col, on))}
              />
            </fieldset>
          </>
        ) : null}

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <WithHelp id="data.featureLookback">
              <label className="field" htmlFor="fv-lookback">
                {t('featureStore.create.lookback')}
              </label>
            </WithHelp>
            <Select
              id="fv-lookback"
              value={lookback}
              onChange={setLookback}
              options={LOOKBACK_OPTIONS.map((o) => ({ value: o.value, label: t(o.label) }))}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label className="field" htmlFor="fv-tags">
              {t('featureStore.create.tags')}
            </label>
              <HelpTip id="workspace.projectTags" />
            </div>
            <input
              id="fv-tags"
              className="input"
              value={tags}
              placeholder={t('featureStore.create.tagsPlaceholder')}
              onChange={(e) => setTags(e.target.value)}
            />
          </div>
        </div>

        <div className="flex items-start gap-3 rounded-lg border border-ink-200 p-3 dark:border-ink-700">
          <Switch checked={online} onChange={setOnline} aria-label={t('featureStore.create.online')} />
          <div className="min-w-0 flex-1 space-y-2">
            <p className="text-sm font-medium">
              <WithHelp id="data.onlineStore">{t('featureStore.create.online')}</WithHelp>
            </p>
            <p className="text-xs text-ink-500">{t('featureStore.create.onlineHint')}</p>
            {online ? (
              <div>
                <div className="flex items-center gap-1">
                  <label className="field" htmlFor="fv-schedule">
                  {t('featureStore.create.schedule')}
                </label>
                  <HelpTip id="data.autoRefresh" />
                </div>
                <Select
                  id="fv-schedule"
                  value={schedule}
                  onChange={setSchedule}
                  options={SCHEDULE_OPTIONS.map((o) => ({ value: o.value, label: t(o.label) }))}
                />
              </div>
            ) : null}
          </div>
        </div>

        {create.isError ? <p className="error">{errorMessage(create.error)}</p> : null}
      </div>
    </Dialog>
  );
}

function ColumnChecklist({
  columns,
  checked,
  onToggle,
}: {
  columns: string[];
  checked: string[];
  onToggle: (column: string, on: boolean) => void;
}) {
  return (
    <div className="grid max-h-44 grid-cols-1 gap-1.5 overflow-y-auto rounded-lg border border-ink-200 p-2 dark:border-ink-700 sm:grid-cols-2">
      {columns.map((col) => (
        <label key={col} className="flex min-w-0 items-center gap-2 text-[13px] text-ink-700 dark:text-ink-200">
          <Checkbox checked={checked.includes(col)} onChange={(on) => onToggle(col, on)} aria-label={col} />
          <span className="truncate">{col}</span>
        </label>
      ))}
    </div>
  );
}
