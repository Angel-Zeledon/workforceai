/**
 * Feature platform panels: where a view's online values live (database or Redis) with a latency
 * check, streaming ingestion, request-time transform sets (create, preview, apply to a deployment).
 */
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Play, Plus, Square, Trash2 } from 'lucide-react';
import { errorMessage } from '@/api/client';
import {
  featPlatformApi,
  guessInputs,
  parseSampleRows,
  type FeatureStreamCreate,
  type FieldType,
  type OnlineStoreKind,
  type StreamKind,
  type TransformOutput,
} from '@/api/featPlatform';
import { featureStoreApi } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { Checkbox } from '@/components/ui/Checkbox';
import { WithHelp } from '@/components/ui/HelpTip';
import { Select } from '@/components/ui/Select';
import { formatDateTime, formatInteger } from '@/i18n/format';
import type { FeatureView } from './featstoreTypes';
import { useConfirmAction } from '@/components/useConfirmAction';

// ----------------------------------------------------------------- online store

export function OnlineStorePanel({ view, editable }: { view: FeatureView; editable: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const store: OnlineStoreKind = view.online_store ?? 'db';
  const backends = useQuery({ queryKey: ['feature-backends'], queryFn: featPlatformApi.backends });
  const [bench, setBench] = useState<Awaited<ReturnType<typeof featPlatformApi.benchmark>> | null>(null);
  const change = useMutation({
    mutationFn: (kind: OnlineStoreKind) => featureStoreApi.update(view.id, { online_store: kind }),
    onSuccess: () => {
      setBench(null);
      void qc.invalidateQueries({ queryKey: ['feature-view', view.id] });
      void qc.invalidateQueries({ queryKey: ['feature-views'] });
    },
  });
  const run = useMutation({ mutationFn: () => featPlatformApi.benchmark(view.id), onSuccess: setBench });
  const redisOk = backends.data?.redis.available ?? false;

  return (
    <>
      {dialog}
    <div className="space-y-3 pt-3" data-testid="online-store-panel">
      <div className="flex flex-wrap items-center gap-2">
        <WithHelp id="data.onlineStore">
          <span className="text-[13px] text-ink-700 dark:text-ink-200">{t('featureStore.platform.store.label')}</span>
        </WithHelp>
        <Select
          className="w-56"
          aria-label={t('featureStore.platform.store.label')}
          value={store}
          disabled={!editable || change.isPending}
          onChange={(v) => {
            if (v !== store) ask({ title: t('featureStore.platform.store.label'), body: t('featureStore.platform.store.confirm'), confirmLabel: t('actions.confirm', { ns: 'common' }), danger: false, onConfirm: () => change.mutate(v as OnlineStoreKind) });
          }}
          options={[
            { value: 'db', label: t('featureStore.platform.store.db') },
            {
              value: 'redis',
              label: redisOk ? t('featureStore.platform.store.redis') : t('featureStore.platform.store.redisOff'),
              disabled: !redisOk && store !== 'redis',
            },
          ]}
        />
        <Button disabled={run.isPending || view.online_row_count === 0} onClick={() => run.mutate()}>
          {run.isPending ? t('featureStore.platform.bench.running') : t('featureStore.platform.bench.run')}
        </Button>
      </div>
      <p className="text-xs text-ink-500">{t('featureStore.platform.store.hint')}</p>
      {!redisOk && backends.isSuccess ? (
        <p className="text-xs text-ink-500">{t('featureStore.platform.store.noRedis')}</p>
      ) : null}
      {change.isError ? <p className="error">{errorMessage(change.error)}</p> : null}
      {run.isError ? <p className="error">{errorMessage(run.error)}</p> : null}
      {bench ? (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-[13px] sm:grid-cols-4" data-testid="benchmark-result">
          <Stat label={t('featureStore.platform.bench.samples')} value={formatInteger(bench.samples)} />
          <Stat label="p50" value={ms(bench.p50_ms)} />
          <Stat label="p95" value={ms(bench.p95_ms)} />
          <Stat label="p99" value={ms(bench.p99_ms)} />
        </dl>
      ) : null}
    </div>
    </>
  );
}

function ms(v: number | null): string {
  return v === null ? '—' : `${v.toFixed(2)} ms`;
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-2">
      <dt className="text-ink-500">{label}</dt>
      <dd className="text-ink-800 dark:text-ink-100">{value}</dd>
    </div>
  );
}

// ---------------------------------------------------------------------- streams

const STREAM_KINDS: StreamKind[] = ['redis_streams', 'kafka', 'platform'];

export function StreamsPanel({ view, editable }: { view: FeatureView; editable: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ['feature-streams', view.id],
    queryFn: () => featPlatformApi.streams(view.id),
    refetchInterval: 15_000,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ['feature-streams', view.id] });
  const toggle = useMutation({
    mutationFn: (v: { id: string; enabled: boolean }) => featPlatformApi.patchStream(v.id, { enabled: v.enabled }),
    onSettled: refresh,
  });
  const remove = useMutation({ mutationFn: featPlatformApi.deleteStream, onSettled: refresh });
  const [adding, setAdding] = useState(false);
  const items = list.data?.items ?? [];

  return (
    <>
      {dialog}
    <div className="space-y-3 pt-3" data-testid="streams-panel">
      <div className="flex items-center gap-2">
        <WithHelp id="data.featureStream">
          <span className="text-[13px] text-ink-700 dark:text-ink-200">{t('featureStore.platform.streams.title')}</span>
        </WithHelp>
        {editable ? (
          <Button className="ml-auto" icon={Plus} onClick={() => setAdding((a) => !a)}>
            {t('featureStore.platform.streams.add')}
          </Button>
        ) : null}
      </div>
      <p className="text-xs text-ink-500">{t('featureStore.platform.streams.hint')}</p>
      {adding ? <StreamForm view={view} kafka={list.data?.kafka_available ?? false} platform={list.data?.platform_available ?? false} onDone={() => { setAdding(false); refresh(); }} /> : null}
      {toggle.isError ? <p className="error">{errorMessage(toggle.error)}</p> : null}
      {remove.isError ? <p className="error">{errorMessage(remove.error)}</p> : null}
      {list.isSuccess && items.length === 0 ? <p className="text-sm text-ink-500">{t('featureStore.platform.streams.none')}</p> : null}
      <ul className="space-y-2">
        {items.map((s) => (
          <li key={s.id} className="rounded-lg border border-[#ececef] p-2.5 text-[13px] dark:border-ink-800">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{s.name}</span>
              <span className="pill-neutral">{t(`featureStore.platform.streams.kind.${s.kind}`)}</span>
              <span className={s.state === 'error' ? 'pill-danger' : s.enabled ? 'pill-success' : 'pill-neutral'}>
                {t(`featureStore.platform.streams.state.${s.enabled ? (s.state === 'error' ? 'error' : 'running') : 'stopped'}`)}
              </span>
              {editable ? (
                <div className="ml-auto flex gap-1.5">
                  <Button
                    icon={s.enabled ? Square : Play}
                    disabled={toggle.isPending}
                    onClick={() => toggle.mutate({ id: s.id, enabled: !s.enabled })}
                  >
                    {s.enabled ? t('featureStore.platform.streams.stop') : t('featureStore.platform.streams.start')}
                  </Button>
                  <Button
                    variant="ghost"
                    icon={Trash2}
                    aria-label={t('featureStore.platform.streams.delete')}
                    onClick={() => {
                      ask({ kind: 'delete', name: s.name, body: t('featureStore.platform.streams.deleteConfirm', { name: s.name }), onConfirm: () => remove.mutate(s.id) });
                    }}
                  />
                </div>
              ) : null}
            </div>
            <p className="mt-1 text-xs text-ink-500">
              {t('featureStore.platform.streams.counts', {
                rows: formatInteger(s.processed_rows),
                rejected: formatInteger(s.rejected_rows),
              })}
              {s.last_message_at ? ` · ${formatDateTime(s.last_message_at)}` : ''}
            </p>
            {s.last_error ? <p className="mt-1 text-xs text-danger-700 dark:text-danger-400">{s.last_error}</p> : null}
            {s.recent_rejects.length > 0 ? (
              <details className="mt-1 text-xs">
                <summary className="cursor-pointer text-ink-600 dark:text-ink-300">{t('featureStore.platform.streams.rejects')}</summary>
                <ul className="mt-1 space-y-0.5">
                  {s.recent_rejects.slice(0, 10).map((r, i) => (
                    <li key={`${r.at}-${i}`} className="text-ink-600 dark:text-ink-300">
                      {formatDateTime(r.at)} · {r.code} · {r.message}
                    </li>
                  ))}
                </ul>
              </details>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
    </>
  );
}

function StreamForm({ view, kafka, platform, onDone }: { view: FeatureView; kafka: boolean; platform: boolean; onDone: () => void }) {
  const { t } = useTranslation('data');
  const [name, setName] = useState('');
  const [kind, setKind] = useState<StreamKind>('redis_streams');
  const [input, setInput] = useState('');
  const [url, setUrl] = useState('');
  const create = useMutation({
    mutationFn: (b: FeatureStreamCreate) => featPlatformApi.createStream(view.id, b),
    onSuccess: onDone,
  });
  const submit = () =>
    create.mutate({
      name: name.trim(),
      kind,
      input: input.trim(),
      ...(kind === 'redis_streams' ? { url: url.trim() } : {}),
      ...(kind === 'kafka' ? { hosts: url.trim() } : {}),
    });
  const ready = name.trim() && input.trim() && (kind === 'platform' || url.trim());
  return (
    <div className="grid gap-2 rounded-lg border border-[#ececef] p-3 sm:grid-cols-2 dark:border-ink-800">
      <label className="text-xs text-ink-600">
        {t('featureStore.platform.streams.name')}
        <input className="input mt-0.5" value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <label className="text-xs text-ink-600">
        {t('featureStore.platform.streams.kindLabel')}
        <Select
          className="mt-0.5"
          aria-label={t('featureStore.platform.streams.kindLabel')}
          value={kind}
          onChange={(v) => setKind(v as StreamKind)}
          options={STREAM_KINDS.map((k) => ({
            value: k,
            label: t(`featureStore.platform.streams.kind.${k}`),
            disabled: (k === 'kafka' && !kafka) || (k === 'platform' && !platform),
          }))}
        />
      </label>
      <label className="text-xs text-ink-600">
        {t('featureStore.platform.streams.input')}
        <input className="input mt-0.5" value={input} onChange={(e) => setInput(e.target.value)} />
      </label>
      {kind !== 'platform' ? (
        <label className="text-xs text-ink-600">
          {kind === 'kafka' ? t('featureStore.platform.streams.hosts') : t('featureStore.platform.streams.url')}
          <input className="input mt-0.5" value={url} onChange={(e) => setUrl(e.target.value)} placeholder={kind === 'kafka' ? 'host:9092' : 'redis://host:6379/0'} />
        </label>
      ) : null}
      {create.isError ? <p className="error sm:col-span-2">{errorMessage(create.error)}</p> : null}
      <div className="sm:col-span-2">
        <Button disabled={!ready || create.isPending} onClick={submit}>
          {t('featureStore.platform.streams.create')}
        </Button>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------- transforms

const FIELD_TYPES: FieldType[] = ['float', 'int', 'string', 'bool', 'timestamp'];

export function TransformsCard({ workspaceId, canWrite }: { workspaceId: string; canWrite: boolean }) {
  const { ask, dialog } = useConfirmAction();
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ['feature-transforms', workspaceId], queryFn: () => featPlatformApi.transforms(workspaceId) });
  const remove = useMutation({
    mutationFn: featPlatformApi.deleteTransform,
    onSettled: () => void qc.invalidateQueries({ queryKey: ['feature-transforms', workspaceId] }),
  });
  const [open, setOpen] = useState(false);
  const items = list.data?.items ?? [];
  return (
    <>
      {dialog}
    <Card
      header={
        <>
          <WithHelp id="data.featureTransform">{t('featureStore.platform.transforms.title')}</WithHelp>
          {canWrite ? (
            <Button className="ml-auto" icon={Plus} onClick={() => setOpen((o) => !o)}>
              {t('featureStore.platform.transforms.new')}
            </Button>
          ) : null}
        </>
      }
    >
      <div className="space-y-3" data-testid="transforms-card">
        <p className="text-xs text-ink-500">{t('featureStore.platform.transforms.hint')}</p>
        {open ? (
          <TransformEditor
            workspaceId={workspaceId}
            onSaved={() => {
              setOpen(false);
              void qc.invalidateQueries({ queryKey: ['feature-transforms', workspaceId] });
            }}
          />
        ) : null}
        {remove.isError ? <p className="error">{errorMessage(remove.error)}</p> : null}
        {list.isSuccess && items.length === 0 ? <p className="text-sm text-ink-500">{t('featureStore.platform.transforms.none')}</p> : null}
        <ul className="space-y-1.5">
          {items.map((tr) => (
            <li key={tr.id} className="flex flex-wrap items-center gap-2 text-[13px]">
              <span className="font-medium">{tr.name}</span>
              <span className="text-xs text-ink-500">{tr.outputs.map((o) => o.name).join(', ')}</span>
              {canWrite ? (
                <Button
                  className="ml-auto"
                  variant="ghost"
                  icon={Trash2}
                  aria-label={t('featureStore.platform.transforms.delete', { name: tr.name })}
                  onClick={() => {
                    ask({ kind: 'delete', name: tr.name, body: t('featureStore.platform.transforms.deleteConfirm', { name: tr.name }), onConfirm: () => remove.mutate(tr.id) });
                  }}
                />
              ) : null}
            </li>
          ))}
        </ul>
      </div>
    </Card>
    </>
  );
}

function TransformEditor({ workspaceId, onSaved }: { workspaceId: string; onSaved: () => void }) {
  const { t } = useTranslation('data');
  const [name, setName] = useState('');
  const [outputs, setOutputs] = useState<TransformOutput[]>([{ name: '', expr: '', dtype: 'float' }]);
  const [sample, setSample] = useState('');
  const inputs = guessInputs(outputs.filter((o) => o.name && o.expr)).map((n) => ({ name: n, dtype: 'float' as FieldType }));
  const rows = parseSampleRows(sample);
  const body = { inputs, outputs: outputs.filter((o) => o.name.trim() && o.expr.trim()) };
  const preview = useMutation({
    mutationFn: () => featPlatformApi.previewTransform(workspaceId, { ...body, rows: rows ?? [] }),
  });
  const save = useMutation({
    mutationFn: () => featPlatformApi.createTransform(workspaceId, { name: name.trim(), ...body }),
    onSuccess: onSaved,
  });
  const set = (i: number, patch: Partial<TransformOutput>) =>
    setOutputs((os) => os.map((o, j) => (j === i ? { ...o, ...patch } : o)));
  return (
    <div className="space-y-2 rounded-lg border border-[#ececef] p-3 dark:border-ink-800">
      <label className="block text-xs text-ink-600">
        {t('featureStore.platform.transforms.name')}
        <input className="input mt-0.5" value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      {outputs.map((o, i) => (
        <div key={i} className="grid gap-2 sm:grid-cols-[10rem_minmax(0,1fr)_7rem]">
          <input className="input" aria-label={t('featureStore.platform.transforms.outputName')} placeholder={t('featureStore.platform.transforms.outputName')} value={o.name} onChange={(e) => set(i, { name: e.target.value })} />
          <input className="input font-mono text-[12.5px]" aria-label={t('featureStore.platform.transforms.formula')} placeholder="amount / (1 + items)" value={o.expr} onChange={(e) => set(i, { expr: e.target.value })} />
          <Select
            aria-label={t('featureStore.platform.transforms.type')}
            value={o.dtype}
            onChange={(v) => set(i, { dtype: v as FieldType })}
            options={FIELD_TYPES.map((f) => ({ value: f, label: f }))}
          />
        </div>
      ))}
      <Button icon={Plus} variant="ghost" onClick={() => setOutputs((os) => [...os, { name: '', expr: '', dtype: 'float' }])}>
        {t('featureStore.platform.transforms.addFormula')}
      </Button>
      {inputs.length > 0 ? (
        <p className="text-xs text-ink-500">{t('featureStore.platform.transforms.reads', { fields: inputs.map((i) => i.name).join(', ') })}</p>
      ) : null}
      <label className="block text-xs text-ink-600">
        {t('featureStore.platform.transforms.sample')}
        <textarea className="input mt-0.5 font-mono text-[12px]" rows={3} value={sample} onChange={(e) => setSample(e.target.value)} placeholder={'{"amount": 40, "items": 3}'} />
      </label>
      {sample.trim() && !rows ? <p className="text-xs text-danger-700">{t('featureStore.platform.transforms.sampleBad')}</p> : null}
      {preview.isError ? <p className="error">{errorMessage(preview.error)}</p> : null}
      {preview.data ? (
        <pre className="max-h-40 overflow-auto rounded bg-ink-50 p-2 text-[12px] dark:bg-ink-800" data-testid="transform-preview">
          {JSON.stringify(preview.data.rows, null, 2)}
          {Object.keys(preview.data.errors).length ? `\n${JSON.stringify(preview.data.errors)}` : ''}
        </pre>
      ) : null}
      {save.isError ? <p className="error">{errorMessage(save.error)}</p> : null}
      <div className="flex gap-2">
        <Button disabled={!rows || body.outputs.length === 0 || preview.isPending} onClick={() => preview.mutate()}>
          {t('featureStore.platform.transforms.preview')}
        </Button>
        <Button variant="primary" disabled={!name.trim() || body.outputs.length === 0 || save.isPending} onClick={() => save.mutate()}>
          {t('featureStore.platform.transforms.save')}
        </Button>
      </div>
    </div>
  );
}

/** Deployment card: which transform sets run on each request after the feature lookups. */
export function DeploymentTransformsCard({ deploymentId, workspaceId, canWrite }: { deploymentId: string; workspaceId: string; canWrite: boolean }) {
  const { t } = useTranslation('data');
  const qc = useQueryClient();
  const all = useQuery({ queryKey: ['feature-transforms', workspaceId], queryFn: () => featPlatformApi.transforms(workspaceId) });
  const applied = useQuery({ queryKey: ['deployment-transforms', deploymentId], queryFn: () => featPlatformApi.deploymentTransforms(deploymentId) });
  const save = useMutation({
    mutationFn: (ids: string[]) => featPlatformApi.setDeploymentTransforms(deploymentId, ids),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['deployment-transforms', deploymentId] }),
  });
  const ids = (applied.data ?? []).map((x) => x.id);
  const items = all.data?.items ?? [];
  if (!all.isSuccess || items.length === 0) return null;
  return (
    <Card header={<WithHelp id="data.featureTransform">{t('featureStore.platform.transforms.deployTitle')}</WithHelp>}>
      <ul className="space-y-1.5" data-testid="deployment-transforms">
        {items.map((tr) => (
          <li key={tr.id} className="flex items-center gap-2 text-[13px]">
            <Checkbox
              checked={ids.includes(tr.id)}
              disabled={!canWrite || save.isPending}
              aria-label={tr.name}
              onChange={(on) => save.mutate(on ? [...ids, tr.id] : ids.filter((x) => x !== tr.id))}
            />
            {tr.name}
          </li>
        ))}
      </ul>
      {save.isError ? <p className="error mt-2">{errorMessage(save.error)}</p> : null}
    </Card>
  );
}
