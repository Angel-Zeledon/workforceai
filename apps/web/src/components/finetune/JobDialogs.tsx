/** Serve a fine-tuned model through the gateway, run an LLM evaluation of base vs tuned, check a hub model. */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { errorMessage } from '@/api/errors';
import { finetuneApi } from '@/api/finetune';
import type { FineTuneJob } from '@/api/finetune';
import { llmApi } from '@/api/llmEndpoints';
import { Dialog } from '@/components/Dialog';
import { HelpField } from '@/components/HelpField';
import { HelpTip } from '@/components/ui/HelpTip';

const SERVER_KINDS = ['vllm', 'openai_compatible', 'ollama'] as const;
const CHECKS = ['exact', 'json_valid'] as const;

export function DeployJobDialog({ wsId, job, onClose }: { wsId: string; job: FineTuneJob; onClose: () => void }) {
  const { t } = useTranslation('models');
  const hosted = job.mode === 'hosted';
  const [name, setName] = useState(job.name.toLowerCase().replace(/[^a-z0-9-]+/g, '-').slice(0, 40));
  const [url, setUrl] = useState('');
  const [key, setKey] = useState('');
  const [kind, setKind] = useState<string>('vllm');
  const m = useMutation({
    mutationFn: () =>
      finetuneApi.deployJob(job.id, {
        endpoint_name: name.trim(),
        ...(hosted ? {} : { base_url: url.trim(), ...(key ? { api_key: key } : {}), server_kind: kind }),
      }),
  });
  const ready = name.trim().length > 0 && (hosted || url.trim().length > 0);
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('finetune.deploy.title')}
      description={job.name}
      footer={
        <button type="button" className="btn-primary" disabled={!ready || m.isPending || !!m.data} onClick={() => m.mutate()}>
          {t('finetune.deploy.go')}
        </button>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-neutral-600">{t(hosted ? 'finetune.deploy.leadHosted' : 'finetune.deploy.leadOwn')}</p>
        <HelpField label={t('finetune.deploy.name')} help="runs.ftDeployName">
          {(id) => <input id={id} className="input" value={name} onChange={(e) => setName(e.target.value)} />}
        </HelpField>
        {!hosted && (
          <>
            <HelpField label={t('finetune.deploy.url')} help="runs.ftDeployUrl">
              {(id) => (
                <input id={id} className="input" placeholder="https://models.example.com/v1" value={url}
                  onChange={(e) => setUrl(e.target.value)} />
              )}
            </HelpField>
            <HelpField label={t('finetune.deploy.key')} help="runs.ftDeployKey">
              {(id) => (
                <input id={id} type="password" autoComplete="off" className="input" value={key}
                  onChange={(e) => setKey(e.target.value)} />
              )}
            </HelpField>
            <HelpField label={t('finetune.deploy.kind')} help="runs.ftDeployKind">
              {(id) => (
                <select id={id} className="input" value={kind} onChange={(e) => setKind(e.target.value)}>
                  {SERVER_KINDS.map((k) => (
                    <option key={k} value={k}>{t(`finetune.deploy.kinds.${k}`)}</option>
                  ))}
                </select>
              )}
            </HelpField>
          </>
        )}
        {m.error && <p role="alert" className="text-sm text-red-600">{errorMessage(m.error)}</p>}
        {m.data && (
          <p role="status" className="text-sm">
            {t('finetune.deploy.done', { name: m.data.endpoint?.name ?? name })}{' '}
            <Link className="underline" to={`/workspaces/${wsId}/llm-endpoints`}>{t('finetune.deploy.open')}</Link>
          </p>
        )}
      </div>
    </Dialog>
  );
}

export function EvaluateJobDialog({ wsId, job, onClose }: { wsId: string; job: FineTuneJob; onClose: () => void }) {
  const { t } = useTranslation('models');
  const eps = useQuery({ queryKey: ['llm-endpoints', wsId], queryFn: () => llmApi.endpoints(wsId) });
  const list = (eps.data ?? []).filter((e) => e.enabled);
  const [base, setBase] = useState('');
  const [tuned, setTuned] = useState('');
  const [check, setCheck] = useState<(typeof CHECKS)[number]>('exact');
  const m = useMutation({
    mutationFn: () => finetuneApi.evaluateJob(job.id, { base_endpoint: base, tuned_endpoint: tuned, checks: [{ type: check }] }),
  });
  const ready = !!base && !!tuned && base !== tuned;
  const options = (
    <>
      <option value="">{t('finetune.evaluate.pick')}</option>
      {list.map((e) => (
        <option key={e.id} value={e.name}>{e.name} · {e.primary_model}</option>
      ))}
    </>
  );
  return (
    <Dialog
      open
      onClose={onClose}
      title={t('finetune.evaluate.title')}
      description={job.name}
      footer={
        <button type="button" className="btn-primary" disabled={!ready || m.isPending || !!m.data} onClick={() => m.mutate()}>
          {t('finetune.evaluate.go')}
        </button>
      }
    >
      <div className="space-y-3">
        <p className="text-sm text-neutral-600">{t('finetune.evaluate.lead')}</p>
        {!eps.isPending && list.length === 0 && <p className="text-sm text-neutral-500">{t('finetune.evaluate.none')}</p>}
        <HelpField label={t('finetune.evaluate.base')} help="runs.ftEvalBase">
          {(id) => <select id={id} className="input" value={base} onChange={(e) => setBase(e.target.value)}>{options}</select>}
        </HelpField>
        <HelpField label={t('finetune.evaluate.tuned')} help="runs.ftEvalTuned">
          {(id) => <select id={id} className="input" value={tuned} onChange={(e) => setTuned(e.target.value)}>{options}</select>}
        </HelpField>
        <HelpField label={t('finetune.evaluate.check')} help="runs.ftEvalCheck">
          {(id) => (
            <select id={id} className="input" value={check} onChange={(e) => setCheck(e.target.value as (typeof CHECKS)[number])}>
              {CHECKS.map((c) => <option key={c} value={c}>{t(`finetune.evaluate.checks.${c}`)}</option>)}
            </select>
          )}
        </HelpField>
        {m.error && <p role="alert" className="text-sm text-red-600">{errorMessage(m.error)}</p>}
        {m.data && (
          <p role="status" className="text-sm">
            {t('finetune.evaluate.done', { rows: m.data.rows })}{' '}
            <Link className="underline" to={`/workspaces/${wsId}/llm-endpoints`}>{t('finetune.evaluate.open')}</Link>
          </p>
        )}
      </div>
    </Dialog>
  );
}

/** "Check a hub model": license and gated flag of owner/name before importing it. */
export function HubLookup({ wsId }: { wsId: string }) {
  const { t } = useTranslation('models');
  const [hub, setHub] = useState('');
  const m = useMutation({ mutationFn: () => finetuneApi.lookup(wsId, hub.trim()) });
  const d = m.data;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <HelpField label={t('finetune.lookup.label')} help="runs.ftHubLookup" className="max-w-sm flex-1">
          {(id) => <input id={id} className="input" placeholder="owner/name" value={hub} onChange={(e) => setHub(e.target.value)} />}
        </HelpField>
        <button type="button" className="btn-secondary text-xs" disabled={hub.trim().length < 3 || m.isPending} onClick={() => m.mutate()}>
          {t('finetune.lookup.go')}
        </button>
      </div>
      {m.error && <p role="alert" className="text-sm text-red-600">{errorMessage(m.error)}</p>}
      {d && (
        <p role="status" className={`text-sm ${d.non_commercial ? 'text-red-700' : ''}`}>
          {t('finetune.lookup.result', {
            license: d.license ?? t('finetune.lookup.unknown'),
            use: t(`finetune.commercial.${d.commercial_use}`),
            gated: d.gated ? t('finetune.lookup.gatedYes') : t('finetune.lookup.gatedNo'),
            catalog: d.in_catalog ? t('finetune.lookup.inCatalog') : t('finetune.lookup.notInCatalog'),
          })}{' '}
          <HelpTip id="runs.ftLicense" />
        </p>
      )}
    </div>
  );
}
