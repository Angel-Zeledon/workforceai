/** Cheaper calls for one endpoint: the answer cache and cheap-first routing (both opt-in). */
import { useState } from 'react';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { errorMessage } from '@/api/client';
import { llmApi } from '@/api/llmEndpoints';
import type { LlmEndpoint } from '@/api/llmEndpoints';
import { llmOptimizerApi } from '@/api/llmOptimizer';
import type { CacheSettings, OptimizerState, RouteSettings } from '@/api/llmOptimizer';
import { NumberInput } from '@/components/ui/DraftInputs';
import { HelpTip } from '@/components/ui/HelpTip';
import type { HelpId } from '@/components/ui/HelpTip';
import { formatInteger } from '@/i18n/format';

const usd = (micro: number) => `$${(micro / 1_000_000).toFixed(micro < 1_000_000 ? 4 : 2)}`;

function Row({ label, help, htmlFor, children }: { label: string; help: HelpId; htmlFor: string; children: ReactNode }) {
  return (
    <div className="space-y-1">
      <span className="flex items-center gap-1.5">
        <label htmlFor={htmlFor} className="text-xs font-medium">
          {label}
        </label>
        <HelpTip id={help} />
      </span>
      {children}
    </div>
  );
}

function CacheCard({ endpoint, state, canWrite }: { endpoint: LlmEndpoint; state: OptimizerState; canWrite: boolean }) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const [form, setForm] = useState<CacheSettings>(state.cache);
  const refresh = () => void qc.invalidateQueries({ queryKey: ['llm-optimizer', endpoint.id] });
  const save = useMutation({ mutationFn: () => llmOptimizerApi.putCache(endpoint.id, { ...form, enabled: true }), onSuccess: refresh });
  const purge = useMutation({ mutationFn: () => llmOptimizerApi.purgeCache(endpoint.id), onSuccess: refresh });
  const off = useMutation({ mutationFn: () => llmOptimizerApi.deleteCache(endpoint.id), onSuccess: refresh });
  const set = (patch: Partial<CacheSettings>) => setForm((f) => ({ ...f, ...patch }));
  const { stats, limits } = state;
  return (
    <section className="card space-y-3" aria-labelledby="llm-cache-h">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="llm-cache-h" className="text-sm font-semibold">
          {t('optimizer.cache.title')}
        </h3>
        <HelpTip id="workspace.llmCache" />
        <span className={state.cache.enabled ? 'pill-success' : 'pill-neutral'}>{state.cache.enabled ? t('optimizer.on') : t('optimizer.off')}</span>
      </div>
      <p className="hint max-w-2xl">{t('optimizer.cache.intro')}</p>
      {!limits.cache_enabled && <p className="hint">{t('optimizer.cache.serverOff')}</p>}
      <dl className="grid grid-cols-3 gap-3 text-xs">
        <div>
          <dt className="text-ink-500">{t('optimizer.cache.entries')}</dt>
          <dd className="text-base font-semibold tabular-nums">{formatInteger(stats.entries)}</dd>
        </div>
        <div>
          <dt className="text-ink-500">{t('optimizer.cache.hits')}</dt>
          <dd className="text-base font-semibold tabular-nums">{formatInteger(stats.hits)}</dd>
        </div>
        <div>
          <dt className="text-ink-500">{t('optimizer.cache.saved')}</dt>
          <dd className="text-base font-semibold tabular-nums">{usd(stats.saved_micro)}</dd>
        </div>
      </dl>
      {canWrite && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Row label={t('optimizer.cache.mode')} help="workspace.llmCacheMode" htmlFor="oc-mode">
            <select id="oc-mode" className="input" value={form.mode} onChange={(e) => set({ mode: e.target.value as CacheSettings['mode'] })}>
              <option value="exact">{t('optimizer.cache.modeExact')}</option>
              <option value="semantic">{t('optimizer.cache.modeSemantic')}</option>
            </select>
          </Row>
          <Row label={t('optimizer.cache.scope')} help="workspace.llmCacheScope" htmlFor="oc-scope">
            <select id="oc-scope" className="input" value={form.scope} onChange={(e) => set({ scope: e.target.value as CacheSettings['scope'] })}>
              <option value="endpoint">{t('optimizer.cache.scopeEndpoint')}</option>
              <option value="user">{t('optimizer.cache.scopeUser')}</option>
            </select>
          </Row>
          <Row label={t('optimizer.cache.ttl')} help="workspace.llmCacheTtl" htmlFor="oc-ttl">
            <NumberInput id="oc-ttl" whole min={60} max={limits.max_ttl_seconds} value={form.ttl_seconds} onChange={(ttl_seconds) => set({ ttl_seconds })} />
          </Row>
          <Row label={t('optimizer.cache.threshold')} help="workspace.llmCacheThreshold" htmlFor="oc-thr">
            <NumberInput id="oc-thr" min={0.8} max={0.999} disabled={form.mode !== 'semantic'} value={form.threshold} onChange={(threshold) => set({ threshold })} />
          </Row>
          <Row label={t('optimizer.cache.maxEntries')} help="workspace.llmCacheEntries" htmlFor="oc-max">
            <NumberInput id="oc-max" whole min={10} max={limits.max_entries} value={form.max_entries} onChange={(max_entries) => set({ max_entries })} />
          </Row>
          <Row label={t('optimizer.cache.maxTemperature')} help="workspace.llmCacheTemperature" htmlFor="oc-temp">
            <NumberInput id="oc-temp" min={0} max={2} value={form.max_temperature} onChange={(max_temperature) => set({ max_temperature })} />
          </Row>
        </div>
      )}
      <p className="hint">{t('optimizer.cache.never')}</p>
      {limits.workspace_cap != null && (
        <p className="hint">{t('optimizer.cache.workspaceCap', { used: formatInteger(limits.workspace_entries), max: formatInteger(limits.workspace_cap) })}</p>
      )}
      {canWrite && (
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-primary" disabled={save.isPending} onClick={() => save.mutate()}>
            {state.cache.enabled ? t('optimizer.save') : t('optimizer.turnOn')}
          </button>
          {state.cache.enabled && (
            <button type="button" className="btn-secondary" disabled={off.isPending} onClick={() => off.mutate()}>
              {t('optimizer.turnOff')}
            </button>
          )}
          <button type="button" className="btn-ghost" disabled={purge.isPending || stats.entries === 0} onClick={() => purge.mutate()}>
            {t('optimizer.cache.purge')}
          </button>
        </div>
      )}
      {(save.error || purge.error || off.error) && (
        <p role="alert" className="error">
          {errorMessage(save.error ?? purge.error ?? off.error)}
        </p>
      )}
    </section>
  );
}

function RouteCard({ endpoint, state, wsId, canWrite }: { endpoint: LlmEndpoint; state: OptimizerState; wsId: string; canWrite: boolean }) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const providers = useQuery({ queryKey: ['llm-providers', wsId], queryFn: () => llmApi.providers(wsId) });
  const cur = state.routing;
  const [form, setForm] = useState<RouteSettings>(
    cur ?? {
      enabled: true,
      cheap_provider_id: endpoint.primary_provider_id,
      cheap_model: '',
      max_input_tokens: 1500,
      simple_only: true,
      percent: 100,
      escalate_on: ['empty', 'refusal'],
    },
  );
  const refresh = () => void qc.invalidateQueries({ queryKey: ['llm-optimizer', endpoint.id] });
  const save = useMutation({ mutationFn: () => llmOptimizerApi.putRouting(endpoint.id, { ...form, enabled: true }), onSuccess: refresh });
  const off = useMutation({ mutationFn: () => llmOptimizerApi.deleteRouting(endpoint.id), onSuccess: refresh });
  const set = (patch: Partial<RouteSettings>) => setForm((f) => ({ ...f, ...patch }));
  const toggle = (k: 'empty' | 'refusal') =>
    set({ escalate_on: form.escalate_on.includes(k) ? form.escalate_on.filter((x) => x !== k) : [...form.escalate_on, k] });
  return (
    <section className="card space-y-3" aria-labelledby="llm-route-h">
      <div className="flex flex-wrap items-center gap-2">
        <h3 id="llm-route-h" className="text-sm font-semibold">
          {t('optimizer.route.title')}
        </h3>
        <HelpTip id="workspace.llmRouting" />
        <span className={cur?.enabled ? 'pill-success' : 'pill-neutral'}>{cur?.enabled ? t('optimizer.on') : t('optimizer.off')}</span>
      </div>
      <p className="hint max-w-2xl">{t('optimizer.route.intro', { model: endpoint.primary_model })}</p>
      {canWrite && (
        <div className="grid gap-3 sm:grid-cols-2">
          <Row label={t('optimizer.route.provider')} help="workspace.llmRouteCheap" htmlFor="or-prov">
            <select id="or-prov" className="input" value={form.cheap_provider_id} onChange={(e) => set({ cheap_provider_id: e.target.value })}>
              {(providers.data ?? []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </Row>
          <Row label={t('optimizer.route.model')} help="workspace.llmRouteCheap" htmlFor="or-model">
            <input id="or-model" className="input font-mono" value={form.cheap_model} maxLength={160} onChange={(e) => set({ cheap_model: e.target.value })} />
          </Row>
          <Row label={t('optimizer.route.maxTokens')} help="workspace.llmRouteSize" htmlFor="or-max">
            <NumberInput id="or-max" whole min={50} value={form.max_input_tokens} onChange={(max_input_tokens) => set({ max_input_tokens })} />
          </Row>
          <Row label={t('optimizer.route.percent')} help="workspace.llmRoutePercent" htmlFor="or-pct">
            <NumberInput id="or-pct" whole min={1} max={100} value={form.percent} onChange={(percent) => set({ percent })} />
          </Row>
          <div className="space-y-1 sm:col-span-2">
            <span className="flex items-center gap-1.5">
              <span className="text-xs font-medium">{t('optimizer.route.escalate')}</span>
              <HelpTip id="workspace.llmRouteEscalate" />
            </span>
            <div className="flex flex-wrap gap-4 text-sm">
              {(['empty', 'refusal'] as const).map((k) => (
                <label key={k} className="flex items-center gap-1.5">
                  <input type="checkbox" checked={form.escalate_on.includes(k)} onChange={() => toggle(k)} />
                  {t(`optimizer.route.on_${k}`)}
                </label>
              ))}
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={form.simple_only} onChange={(e) => set({ simple_only: e.target.checked })} />
                {t('optimizer.route.simpleOnly')}
              </label>
            </div>
          </div>
        </div>
      )}
      {!canWrite && cur && (
        <p className="text-sm">{t('optimizer.route.summary', { model: cur.cheap_model, tokens: formatInteger(cur.max_input_tokens), percent: cur.percent })}</p>
      )}
      <p className="hint">{t('optimizer.route.billing')}</p>
      {canWrite && (
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn-primary" disabled={save.isPending || !form.cheap_model.trim()} onClick={() => save.mutate()}>
            {cur?.enabled ? t('optimizer.save') : t('optimizer.turnOn')}
          </button>
          {cur && (
            <button type="button" className="btn-secondary" disabled={off.isPending} onClick={() => off.mutate()}>
              {t('optimizer.turnOff')}
            </button>
          )}
        </div>
      )}
      {(save.error || off.error) && (
        <p role="alert" className="error">
          {errorMessage(save.error ?? off.error)}
        </p>
      )}
    </section>
  );
}

export function OptimizerPanel({ wsId, endpoint, canWrite }: { wsId: string; endpoint: LlmEndpoint; canWrite: boolean }) {
  const { t } = useTranslation('llm');
  const q = useQuery({ queryKey: ['llm-optimizer', endpoint.id], queryFn: () => llmOptimizerApi.get(endpoint.id) });
  if (q.isError) {
    return (
      <p role="alert" className="error">
        {errorMessage(q.error)}
      </p>
    );
  }
  if (!q.data) return <div className="card text-sm text-ink-500">{t('optimizer.loading')}</div>;
  return (
    <div className="space-y-4">
      <CacheCard key={`c-${q.dataUpdatedAt}`} endpoint={endpoint} state={q.data} canWrite={canWrite} />
      <RouteCard key={`r-${q.dataUpdatedAt}`} endpoint={endpoint} state={q.data} wsId={wsId} canWrite={canWrite} />
    </div>
  );
}
