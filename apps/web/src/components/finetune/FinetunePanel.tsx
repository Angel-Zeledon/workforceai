import { HelpLabel } from '@/components/ui/HelpLabel';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { errorMessage } from '@/api/client';
import { dataSourcesApi } from '@/api/endpoints';
import { finetuneApi } from '@/api/finetune';
import type { FineTuneJob, FineTuneMode, FoundationModel } from '@/api/finetune';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { DeployJobDialog, EvaluateJobDialog, HubLookup } from './JobDialogs';

const MODES: FineTuneMode[] = ['classification', 'ner', 'llm_lora', 'llm_qlora', 'hosted'];

export function FinetunePanel({ wsId }: { wsId: string }) {
  const { t } = useTranslation('models');
  const qc = useQueryClient();
  const [kind, setKind] = useState('');
  const [q, setQ] = useState('');
  const [commercialOnly, setCommercialOnly] = useState(false);
  const [creating, setCreating] = useState<string | null>(null);
  const [compareId, setCompareId] = useState<string | null>(null);
  const [importing, setImporting] = useState<FoundationModel | null>(null);
  const [deploying, setDeploying] = useState<FineTuneJob | null>(null);
  const [evaluating, setEvaluating] = useState<FineTuneJob | null>(null);

  const models = useQuery({
    queryKey: ['foundation-models', wsId, kind, q, commercialOnly],
    queryFn: () =>
      finetuneApi.models(wsId, {
        kind: kind || undefined,
        q: q || undefined,
        commercial_only: commercialOnly || undefined,
      }),
  });
  const jobs = useQuery({
    queryKey: ['finetune-jobs', wsId],
    queryFn: () => finetuneApi.jobs(wsId),
    refetchInterval: (query) =>
      query.state.data?.some((j) => j.status === 'queued' || j.status === 'running') ? 5000 : false,
  });
  const config = useQuery({ queryKey: ['finetune-config', wsId], queryFn: () => finetuneApi.config(wsId) });
  const invalidate = () => qc.invalidateQueries({ queryKey: ['finetune-jobs', wsId] });
  const act = useMutation({
    mutationFn: (a: { id: string; op: 'cancel' | 'refresh' | 'remove' }) => finetuneApi[a.op](a.id),
    onSuccess: invalidate,
  });

  const cfg = config.data;
  return (
    <section className="space-y-6" aria-labelledby="ft-title">
      <header>
        <h2 id="ft-title" className="text-lg font-semibold">{t('finetune.title')}</h2>
        <p className="text-sm text-neutral-500">{t('finetune.intro')}</p>
        {cfg && (
          <p className="mt-1 text-xs text-neutral-500">
            {cfg.max_jobs_per_month === null
              ? t('finetune.usageNoCap', { used: cfg.jobs_this_month })
              : t('finetune.usage', { used: cfg.jobs_this_month, max: cfg.max_jobs_per_month })}
          </p>
        )}
      </header>

      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="font-medium">{t('finetune.jobs')}</h3>
          <button type="button" className="btn-primary" onClick={() => setCreating('')}>
            {t('finetune.new')}
          </button>
        </div>
        {jobs.data && jobs.data.length === 0 && <p className="text-sm text-neutral-500">{t('finetune.noJobs')}</p>}
        <ul className="space-y-2">
          {(jobs.data ?? []).map((j) => (
            <JobRow key={j.id} job={j} onAct={(op) => act.mutate({ id: j.id, op })} onCompare={() => setCompareId(j.id)}
              onDeploy={() => setDeploying(j)} onEvaluate={() => setEvaluating(j)} />
          ))}
        </ul>
        {act.error && <p role="alert" className="text-sm text-red-600">{errorMessage(act.error)}</p>}
      </div>

      <div className="space-y-3">
        <h3 className="font-medium">{t('finetune.catalog')}</h3>
        <HubLookup wsId={wsId} />
        <div className="flex flex-wrap items-center gap-3">
          <input className="input max-w-xs" aria-label={t('finetune.search')} placeholder={t('finetune.search')}
            value={q} onChange={(e) => setQ(e.target.value)} />
          <select className="input max-w-[12rem]" aria-label={t('finetune.allKinds')} value={kind}
            onChange={(e) => setKind(e.target.value)}>
            <option value="">{t('finetune.allKinds')}</option>
            {(['classifier', 'ner', 'embedding', 'llm', 'vision'] as const).map((k) => (
              <option key={k} value={k}>{t(`finetune.kind.${k}`)}</option>
            ))}
          </select>
          <span className="inline-flex items-center gap-1.5">
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={commercialOnly} onChange={(e) => setCommercialOnly(e.target.checked)} />
              {t('finetune.commercialOnly')}
            </label>
            <HelpTip id="runs.ftLicense" />
          </span>
        </div>
        {models.data && models.data.items.length === 0 && <p className="text-sm text-neutral-500">{t('finetune.noModels')}</p>}
        <ul className="grid gap-3 md:grid-cols-2">
          {(models.data?.items ?? []).map((m) => (
            <li key={m.slug} className="card-tight space-y-1">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="font-medium">{m.name}</div>
                  <div className="font-mono text-xs text-neutral-500">{m.hub_id}</div>
                </div>
                <span className={`rounded px-2 py-0.5 text-xs ${m.non_commercial ? 'bg-red-100 text-red-800' : 'bg-neutral-100 text-neutral-700'}`}>
                  {t(`finetune.commercial.${m.commercial_use}`)} · {m.license}
                </span>
              </div>
              <div className="text-xs text-neutral-500">
                {t(`finetune.kind.${m.kind}`)} · {t('finetune.params', { m: m.params_m })} · {t('finetune.size', { gb: m.size_gb })} ·{' '}
                {t('finetune.gpu', { gb: m.vram_infer_gb })}
                {m.gated && <> · {t('finetune.gated')} <HelpTip id="runs.ftGated" /></>}
              </div>
              <div className="flex gap-2 pt-1">
                <button type="button" className="btn-secondary text-xs" onClick={() => setImporting(m)}>
                  {t('finetune.import')}
                </button>
                {m.finetune_modes.length > 0 && (
                  <button type="button" className="btn-secondary text-xs" onClick={() => setCreating(m.slug)}>
                    {t('finetune.new')}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      </div>

      {importing && <ImportDialog wsId={wsId} model={importing} onClose={() => setImporting(null)} />}
      {creating !== null && (
        <CreateDialog wsId={wsId} models={models.data?.items ?? []} initial={creating} onClose={() => setCreating(null)}
          onCreated={() => { setCreating(null); void invalidate(); }} />
      )}
      {deploying && <DeployJobDialog wsId={wsId} job={deploying} onClose={() => setDeploying(null)} />}
      {evaluating && <EvaluateJobDialog wsId={wsId} job={evaluating} onClose={() => setEvaluating(null)} />}
      {compareId && <CompareDialog id={compareId} onClose={() => setCompareId(null)} />}
    </section>
  );
}

function JobRow({ job, onAct, onCompare, onDeploy, onEvaluate }: {
  job: FineTuneJob;
  onAct: (op: 'cancel' | 'refresh' | 'remove') => void;
  onCompare: () => void;
  onDeploy: () => void;
  onEvaluate: () => void;
}) {
  const { t } = useTranslation('models');
  const active = job.status === 'queued' || job.status === 'running';
  return (
    <li className="card-tight flex flex-wrap items-center justify-between gap-2">
      <div>
        <div className="font-medium">{job.name}</div>
        <div className="text-xs text-neutral-500">
          {t(`finetune.mode.${job.mode}`)} · {job.base_model} · {t(`finetune.status.${job.status}`)}
          {active && ` · ${t('finetune.progress', { pct: Math.round(job.progress * 100) })}`}
          {job.error_code && ` · ${t('finetune.error', { code: job.error_code })}`}
        </div>
      </div>
      <div className="flex gap-2">
        {job.mode === 'hosted' && active && <button type="button" className="btn-secondary text-xs" onClick={() => onAct('refresh')}>{t('finetune.refresh')}</button>}
        {active && <button type="button" className="btn-secondary text-xs" onClick={() => onAct('cancel')}>{t('finetune.cancel')}</button>}
        {job.status === 'succeeded' && <button type="button" className="btn-secondary text-xs" onClick={onCompare}>{t('finetune.compare')}</button>}
        {job.status === 'succeeded' && (job.mode === 'hosted' || job.mode === 'llm_lora' || job.mode === 'llm_qlora') && <button type="button" className="btn-secondary text-xs" onClick={onDeploy}>{t('finetune.deploy.open_btn')}</button>}
        {job.status === 'succeeded' && job.mode === 'hosted' && <button type="button" className="btn-secondary text-xs" onClick={onEvaluate}>{t('finetune.evaluate.open_btn')}</button>}
        {!active && <button type="button" className="btn-secondary text-xs" onClick={() => onAct('remove')}>{t('finetune.delete')}</button>}
      </div>
    </li>
  );
}

function ImportDialog({ wsId, model, onClose }: { wsId: string; model: FoundationModel; onClose: () => void }) {
  const { t } = useTranslation('models');
  const [ack, setAck] = useState(false);
  const m = useMutation({
    mutationFn: () => finetuneApi.importModel(wsId, { model: model.slug, acknowledge_license: ack }),
    onSuccess: onClose,
  });
  const needsAck = model.commercial_use !== 'yes';
  return (
    <Dialog open onClose={onClose} title={t('finetune.import')} description={model.name}
      footer={<button type="button" className="btn-primary" disabled={m.isPending || (needsAck && !ack)} onClick={() => m.mutate()}>{t('finetune.import')}</button>}>
      {model.non_commercial && <p className="mb-2 text-sm text-red-700">{t('finetune.nonCommercialWarn')}</p>}
      {needsAck && (
        <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
          {t('finetune.licenseAck', { license: model.license })}
        </label><HelpTip id="runs.ftLicense" /></span>
      )}
      {m.error && <p role="alert" className="mt-2 text-sm text-red-600">{errorMessage(m.error)}</p>}
    </Dialog>
  );
}

function CreateDialog({ wsId, models, initial, onClose, onCreated }: {
  wsId: string; models: FoundationModel[]; initial: string; onClose: () => void; onCreated: () => void;
}) {
  const { t } = useTranslation('models');
  const cfg = useQuery({ queryKey: ['finetune-config', wsId], queryFn: () => finetuneApi.config(wsId) });
  const sources = useQuery({ queryKey: ['data-sources', wsId], queryFn: () => dataSourcesApi.list(wsId) });
  const [mode, setMode] = useState<FineTuneMode>('classification');
  const [base, setBase] = useState(initial);
  const [ds, setDs] = useState('');
  const [agent, setAgent] = useState('');
  const [provider, setProvider] = useState('');
  const [name, setName] = useState('');
  const [cols, setCols] = useState<Record<string, string>>({});
  const [epochs, setEpochs] = useState('');
  const [ack, setAck] = useState(false);
  const set = (k: string, v: string) => setCols((c) => ({ ...c, [k]: v }));
  const chosen = models.find((m) => m.slug === base);
  const candidates = models.filter((m) => m.finetune_modes.includes(mode));
  const fields: [string, string, string][] =
    mode === 'classification' ? [['text_column', 'text', ''], ['label_column', 'label', '']]
    : mode === 'ner' ? [['tokens_column', 'tokens', ''], ['tags_column', 'tags', '']]
    : [['prompt_column', 'prompt', ''], ['response_column', 'response', '']];
  const create = useMutation({
    mutationFn: () => finetuneApi.create(wsId, {
      mode, base_model: base, data_source_id: ds, name: name || undefined,
      config: { ...cols, ...(epochs ? { epochs: Number(epochs) } : {}) },
      agent_id: mode === 'hosted' ? undefined : agent || undefined,
      provider_id: mode === 'hosted' ? provider || undefined : undefined,
      register_as: name || undefined,
      acknowledge_license: ack,
    }),
    onSuccess: onCreated,
  });
  return (
    <Dialog open onClose={onClose} title={t('finetune.new')} size="lg"
      footer={<button type="button" className="btn-primary" disabled={create.isPending || !base || !ds} onClick={() => create.mutate()}>{t('finetune.create')}</button>}>
      <div className="space-y-3">
        <HelpLabel help="runs.ftLora" label={t('finetune.f.mode')} className="block text-sm">
          <select className="input mt-1" value={mode} onChange={(e) => { setMode(e.target.value as FineTuneMode); setBase(''); }}>
            {MODES.filter((m) => cfg.data?.modes.includes(m) ?? true).map((m) => <option key={m} value={m}>{t(`finetune.mode.${m}`)}</option>)}
          </select>
        </HelpLabel>
        <HelpLabel help="runs.ftBase" label={t('finetune.f.base')} className="block text-sm">
          {mode === 'hosted' ? (
            <input className="input mt-1" value={base} onChange={(e) => setBase(e.target.value)} />
          ) : (
            <select className="input mt-1" value={base} onChange={(e) => setBase(e.target.value)}>
              <option value="">{t('finetune.f.pick')}</option>
              {candidates.map((m) => <option key={m.slug} value={m.slug}>{m.name} ({m.license})</option>)}
            </select>
          )}
        </HelpLabel>
        {chosen && chosen.commercial_use !== 'yes' && (
          <span className="inline-flex items-center gap-1.5"><label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
            {t('finetune.licenseAck', { license: chosen.license })}
          </label><HelpTip id="runs.ftLicense" /></span>
        )}
        <HelpLabel help="runs.ftDataset" label={t('finetune.f.data')} className="block text-sm">
          <select className="input mt-1" value={ds} onChange={(e) => setDs(e.target.value)}>
            <option value="">{t('finetune.f.pick')}</option>
            {(sources.data ?? []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </HelpLabel>
        {fields.map(([key, label]) => (
          <HelpLabel key={key} help="runs.ftColumn" label={t(`finetune.f.${label}` as 'finetune.f.text')} className="block text-sm">
            <input className="input mt-1" value={cols[key] ?? ''} onChange={(e) => set(key, e.target.value)} />
          </HelpLabel>
        ))}
        <HelpLabel help="runs.ftEpochs" label={t('finetune.f.epochs')} className="block text-sm">
          <input className="input mt-1 max-w-[8rem]" inputMode="numeric" value={epochs} onChange={(e) => setEpochs(e.target.value)} />
        </HelpLabel>
        {mode === 'hosted' ? (
          <HelpLabel help="runs.ftHosted" label={t('finetune.f.provider')} className="block text-sm">
            <select className="input mt-1" value={provider} onChange={(e) => setProvider(e.target.value)}>
              <option value="">{t('finetune.f.pick')}</option>
              {(cfg.data?.providers ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </HelpLabel>
        ) : (
          <HelpLabel help="runs.ftVram" label={t('finetune.f.agent')} className="block text-sm">
            <select className="input mt-1" value={agent} onChange={(e) => setAgent(e.target.value)}>
              <option value="">{(cfg.data?.agents.length ?? 0) === 0 ? t('finetune.f.noAgent') : t('finetune.f.pick')}</option>
              {(cfg.data?.agents ?? []).filter((a) => a.status === 'online').map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </HelpLabel>
        )}
        <HelpLabel help="runs.ftName" label={t('finetune.f.name')} className="block text-sm">
          <input className="input mt-1" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        </HelpLabel>
        {create.error && <p role="alert" className="text-sm text-red-600">{errorMessage(create.error)}</p>}
      </div>
    </Dialog>
  );
}

function CompareDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { t } = useTranslation('models');
  const cmp = useQuery({ queryKey: ['finetune-compare', id], queryFn: () => finetuneApi.compare(id) });
  const d = cmp.data;
  return (
    <Dialog open onClose={onClose} title={t('finetune.cmp.title')} size="lg">
      {cmp.error && <p role="alert" className="text-sm text-red-600">{errorMessage(cmp.error)}</p>}
      {d && (
        <div className="space-y-3">
          <p className="text-sm">{t(`finetune.cmp.verdict.${d.verdict}`)} <HelpTip id="runs.ftEvalSplit" /></p>
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-neutral-500">
                <th>{t('finetune.cmp.metric')}</th><th>{t('finetune.cmp.base')}</th>
                <th>{t('finetune.cmp.tuned')}</th><th>{t('finetune.cmp.delta')}</th>
              </tr>
            </thead>
            <tbody>
              {d.metrics.map((r) => (
                <tr key={r.metric}>
                  <td className="font-mono">{r.metric}</td><td>{r.base.toFixed(3)}</td><td>{r.tuned.toFixed(3)}</td>
                  <td className={r.improved ? 'text-green-700' : 'text-red-700'}>{r.delta > 0 ? '+' : ''}{r.delta.toFixed(3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {d.samples.length > 0 && (
            <div>
              <h4 className="text-sm font-medium">{t('finetune.cmp.samples')}</h4>
              <ul className="space-y-2 text-xs">
                {d.samples.slice(0, 5).map((s, i) => (
                  <li key={i} className="card-tight">
                    <div>{s.input}</div>
                    <div>{t('finetune.cmp.expected')}: {s.expected}</div>
                    <div>{t('finetune.cmp.base')}: {s.base}</div>
                    <div>{t('finetune.cmp.tuned')}: {s.tuned}</div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Dialog>
  );
}
