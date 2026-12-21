/**
 * The "LLMs" tab of the Models section: providers, endpoints, prices, and an
 * endpoint's detail (`?endpoint=<id>`). Read-only for viewers, providers and
 * prices are admin-only (the API enforces the same).
 */

import { CostsPanel } from './CostsPanel';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useSearchParams } from 'react-router-dom';
import { Plug, Plus, Server } from 'lucide-react';
import { ConfirmDialog } from '@/components/ConfirmDialog';
import { readNumber } from '@/lib/numberText';
import { EmptyState } from '@/components/ui/EmptyState';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { llmApi } from '@/api/llmEndpoints';
import type { LlmEndpoint, LlmProvider, LlmProviderTestResult } from '@/api/llmEndpoints';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { LlmEvalPanel } from '@/components/llmeval/LlmEvalPanel';
import { EndpointDetail } from './EndpointDetail';
import { EndpointDialog } from './EndpointDialog';
import { ProviderDialog, TestResult } from './ProviderDialog';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

const usd = (v: number) => `$${v < 1 ? v.toFixed(4) : v.toFixed(2)}`;

function ProvidersSection({ wsId, isAdmin }: { wsId: string; isAdmin: boolean }) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const config = useQuery({ queryKey: ['llm-config', wsId], queryFn: () => llmApi.config(wsId) });
  const providers = useQuery({
    queryKey: ['llm-providers', wsId],
    queryFn: () => llmApi.providers(wsId),
  });
  const [dialog, setDialog] = useState<{ provider: LlmProvider | null } | null>(null);
  const [removing, setRemoving] = useState<LlmProvider | null>(null);
  const [results, setResults] = useState<Record<string, LlmProviderTestResult>>({});
  const test = useMutation({
    mutationFn: (p: LlmProvider) => llmApi.testProvider(wsId, { provider_id: p.id }),
    onSuccess: (r, p) => setResults((cur) => ({ ...cur, [p.id]: r })),
  });
  const remove = useMutation({
    mutationFn: (p: LlmProvider) => llmApi.deleteProvider(p.id),
    onSuccess: () => {
      setRemoving(null);
      void qc.invalidateQueries({ queryKey: ['llm-providers', wsId] });
    },
  });
  const list = providers.data ?? [];

  return (
    <section aria-labelledby="llm-providers-h" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 id="llm-providers-h" className="text-base font-semibold">
            {t('providers.title')} <HelpTip id="workspace.llmProvider" />
          </h2>
          <p className="hint max-w-2xl">{t('providers.intro')}</p>
        </div>
        {isAdmin && config.data && (
          <button type="button" className="btn-primary" onClick={() => setDialog({ provider: null })}>
            <Plus className="mr-1 inline h-4 w-4" aria-hidden />
            {t('providers.add')}
          </button>
        )}
      </div>
      {!isAdmin && <p className="hint">{t('providers.adminOnly')}</p>}
      {providers.isError && (
        <p role="alert" className="error">
          {errorMessage(providers.error)}
        </p>
      )}
      {providers.data && list.length === 0 && (
        <EmptyState icon={Server} title={t('providers.emptyTitle')} description={t('providers.emptyBody')} />
      )}
      <ul className="space-y-2">
        {list.map((p) => (
          <li key={p.id} className="card space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <p className="font-medium" data-i18n-ignore>
                  {p.name}
                </p>
                <p className="break-all font-mono text-xs text-ink-500 dark:text-ink-400" data-i18n-ignore>
                  {p.base_url}
                </p>
                <p className="mt-1 flex flex-wrap gap-2 text-xs text-ink-600 dark:text-ink-300">
                  <span>{p.has_api_key ? t('providers.withKey') : t('providers.noKey')}</span>
                  {p.local && <span>{t('providers.local')}</span>}
                  {!p.enabled && <span>{t('providers.disabled')}</span>}
                </p>
              </div>
              {isAdmin && (
                <div className="flex gap-2">
                  <button
                    type="button"
                    className="btn-secondary text-xs"
                    disabled={test.isPending}
                    onClick={() => test.mutate(p)}
                  >
                    <Plug className="mr-1 inline h-3.5 w-3.5" aria-hidden />
                    {test.isPending && test.variables?.id === p.id ? t('providers.testing') : t('providers.test')}
                  </button>
                  <button type="button" className="btn-secondary text-xs" onClick={() => setDialog({ provider: p })}>
                    {t('providers.edit')}
                  </button>
                  <button type="button" className="btn-ghost text-xs text-danger-700 dark:text-danger-400" onClick={() => setRemoving(p)}>
                    {t('providers.delete')}
                  </button>
                </div>
              )}
            </div>
            {results[p.id] && <TestResult result={results[p.id]!} />}
          </li>
        ))}
      </ul>
      {dialog && config.data && (
        <ProviderDialog
          key={dialog.provider?.id ?? 'new'}
          open
          onClose={() => setDialog(null)}
          wsId={wsId}
          config={config.data}
          provider={dialog.provider}
        />
      )}
      <ConfirmDialog
        open={!!removing}
        title={t('providers.deleteTitle')}
        body={t('providers.deleteBody')}
        confirmLabel={t('providers.delete')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => {
          setRemoving(null);
          remove.reset();
        }}
      />
    </section>
  );
}

function EndpointRow({
  e,
  canWrite,
  onOpen,
  onEdit,
  onDelete,
}: {
  e: LlmEndpoint;
  canWrite: boolean;
  onOpen: () => void;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const { t } = useTranslation('llm');
  const pct = Math.min(e.budget_used_pct ?? 0, 100);
  return (
    <li className="card space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <button type="button" className="font-mono text-sm font-semibold underline-offset-2 hover:underline" onClick={onOpen} data-i18n-ignore>
            {e.name}
          </button>
          {!e.enabled && <span className="ml-2 text-xs text-ink-500">{t('endpoints.off')}</span>}
          <p className="text-xs text-ink-500 dark:text-ink-400" data-i18n-ignore>
            {e.primary_provider_name} / {e.primary_model}
            {e.fallback_model ? ` -> ${e.fallback_provider_name} / ${e.fallback_model}` : ''}
          </p>
        </div>
        <div className="flex gap-2">
          <button type="button" className="btn-secondary text-xs" onClick={onOpen}>
            {t('endpoints.open')}
          </button>
          {canWrite && (
            <>
              <button type="button" className="btn-secondary text-xs" onClick={onEdit}>
                {t('providers.edit')}
              </button>
              <button type="button" className="btn-ghost text-xs text-danger-700 dark:text-danger-400" onClick={onDelete}>
                {t('endpoints.delete')}
              </button>
            </>
          )}
        </div>
      </div>
      <div>
        {e.monthly_budget_usd != null ? (
          <>
            <div
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(pct)}
              aria-label={t('endpoints.spent', { spent: usd(e.spent_usd), budget: usd(e.monthly_budget_usd) })}
              className="h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
            >
              <div className={`h-full ${pct >= 100 ? 'bg-danger-600' : 'bg-accent-600'}`} style={{ width: `${pct}%` }} />
            </div>
            <p className="mt-1 text-xs tabular-nums text-ink-600 dark:text-ink-300">
              {t('endpoints.spent', { spent: usd(e.spent_usd), budget: usd(e.monthly_budget_usd) })}
            </p>
          </>
        ) : (
          <p className="text-xs tabular-nums text-ink-600 dark:text-ink-300">
            {t('endpoints.spentNoBudget', { spent: usd(e.spent_usd) })}
          </p>
        )}
      </div>
    </li>
  );
}

function PricesSection({ wsId, isAdmin }: { wsId: string; isAdmin: boolean }) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const prices = useQuery({ queryKey: ['llm-prices', wsId], queryFn: () => llmApi.prices(wsId) });
  const [model, setModel] = useState('');
  const [input, setInput] = useState('');
  const [output, setOutput] = useState('');
  const refresh = () => void qc.invalidateQueries({ queryKey: ['llm-prices', wsId] });
  const put = useMutation({
    mutationFn: async () =>
      llmApi.putPrice(wsId, {
        model: model.trim(),
        input_per_mtok: readNumber(input, t('prices.input')) ?? 0,
        output_per_mtok: readNumber(output, t('prices.output')) ?? 0,
      }),
    onSuccess: () => {
      setModel('');
      setInput('');
      setOutput('');
      refresh();
    },
  });
  const reset = useMutation({ mutationFn: (m: string) => llmApi.deletePrice(wsId, m), onSuccess: refresh });
  const valid = model.trim() !== '' && input.trim() !== '' && output.trim() !== '';

  return (
    <section aria-labelledby="llm-prices-h" className="space-y-3">
      <h2 id="llm-prices-h" className="text-base font-semibold">
        {t('prices.title')} <HelpTip id="workspace.llmPrice" />
      </h2>
      <p className="hint max-w-2xl">{t('prices.intro')}</p>
      <div className="overflow-x-auto rounded-lg border border-ink-200 dark:border-ink-800">
        <table className="w-full text-left text-xs">
          <thead className="bg-ink-50 dark:bg-ink-900">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">{t('prices.model')}</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{t('prices.input')}</th>
              <th scope="col" className="px-3 py-2 text-right font-medium">{t('prices.output')}</th>
              <th scope="col" className="px-3 py-2 font-medium">{t('prices.source')}</th>
              <th scope="col" className="px-3 py-2"><span className="sr-only">{t('prices.reset')}</span></th>
            </tr>
          </thead>
          <tbody>
            {(prices.data ?? []).map((p) => (
              <tr key={p.model} className="border-t border-ink-100 dark:border-ink-800">
                <td className="px-3 py-1.5 font-mono" data-i18n-ignore>{p.model}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{p.input_per_mtok}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">{p.output_per_mtok}</td>
                <td className="px-3 py-1.5">{p.source === 'custom' ? t('prices.custom') : t('prices.default')}</td>
                <td className="px-3 py-1.5 text-right">
                  {isAdmin && p.source === 'custom' && (
                    <button type="button" className="btn-ghost text-xs" onClick={() => reset.mutate(p.model)}>
                      {t('prices.reset')}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {isAdmin ? (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (valid) put.mutate();
          }}
        >
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-pr-model" className="label">{t('prices.model')}</label>
              <HelpTip id="workspace.llmModel" />
            </div>
            <input id="llm-pr-model" className="input font-mono" value={model} onChange={(e) => setModel(e.target.value)} />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-pr-in" className="label">{t('prices.input')}</label>
              <HelpTip id="workspace.llmPrice" />
            </div>
            <input id="llm-pr-in" className="input w-28" inputMode="decimal" value={input} onChange={(e) => setInput(e.target.value)} />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-pr-out" className="label">{t('prices.output')}</label>
              <HelpTip id="workspace.llmPrice" />
            </div>
            <input id="llm-pr-out" className="input w-28" inputMode="decimal" value={output} onChange={(e) => setOutput(e.target.value)} />
          </div>
          <button type="submit" className="btn-secondary" disabled={!valid || put.isPending}>
            {t('prices.save')}
          </button>
          {put.error && (
            <ErrorBanner error={put.error} />
          )}
        </form>
      ) : (
        <p className="hint">{t('prices.adminOnly')}</p>
      )}
    </section>
  );
}

type LlmView = 'endpoints' | 'eval' | 'costs';

function ViewSwitch({ view, onChange }: { view: LlmView; onChange: (v: LlmView) => void }) {
  const { t } = useTranslation('llm');
  const cls = (on: boolean) => (on ? 'btn-primary text-xs' : 'btn-secondary text-xs');
  return (
    <div className="flex gap-2" role="group" aria-label={t('eval.viewSwitch')}>
      <button type="button" className={cls(view === 'endpoints')} aria-pressed={view === 'endpoints'} onClick={() => onChange('endpoints')}>{t('eval.viewEndpoints')}</button>
      <button type="button" className={cls(view === 'eval')} aria-pressed={view === 'eval'} onClick={() => onChange('eval')}>{t('eval.viewEval')}</button>
      <button type="button" className={cls(view === 'costs')} aria-pressed={view === 'costs'} onClick={() => onChange('costs')}>{t('costs.view')}</button>
    </div>
  );
}

export function LlmPanel({ wsId }: { wsId: string }) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const { isAdmin, canWrite } = useWorkspaceAccess(wsId);
  const [params, setParams] = useSearchParams();
  const config = useQuery({ queryKey: ['llm-config', wsId], queryFn: () => llmApi.config(wsId) });
  const providers = useQuery({
    queryKey: ['llm-providers', wsId],
    queryFn: () => llmApi.providers(wsId),
    enabled: config.data?.enabled === true,
  });
  const endpoints = useQuery({
    queryKey: ['llm-endpoints', wsId],
    queryFn: () => llmApi.endpoints(wsId),
    enabled: config.data?.enabled === true,
  });
  const [dialog, setDialog] = useState<{ endpoint: LlmEndpoint | null } | null>(null);
  const [removing, setRemoving] = useState<LlmEndpoint | null>(null);
  const remove = useMutation({
    mutationFn: (e: LlmEndpoint) => llmApi.deleteEndpoint(e.id),
    onSuccess: () => {
      setRemoving(null);
      void qc.invalidateQueries({ queryKey: ['llm-endpoints', wsId] });
    },
  });

  if (config.isLoading) return <div className="card text-sm text-ink-500">{t('providers.testing')}</div>;
  if (config.isError) {
    return (
      <p role="alert" className="error">
        {errorMessage(config.error)}
      </p>
    );
  }
  if (!config.data?.enabled) {
    return <EmptyState icon={Plug} title={t('off.title')} description={t('off.body')} />;
  }

  const setView = (v: LlmView) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (v !== 'endpoints') next.set('view', v);
        else next.delete('view');
        next.delete('endpoint');
        return next;
      },
      { replace: true },
    );
  const selectedId = params.get('endpoint');
  const selected = (endpoints.data ?? []).find((e) => e.id === selectedId);
  const select = (id: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set('endpoint', id);
        else next.delete('endpoint');
        return next;
      },
      { replace: true },
    );
  if (selected) {
    return <EndpointDetail wsId={wsId} endpoint={selected} canCall={canWrite} onBack={() => select(null)} />;
  }

  if (params.get('view') === 'eval') {
    return (
      <div className="space-y-4">
        <ViewSwitch view="eval" onChange={setView} />
        <LlmEvalPanel wsId={wsId} canWrite={canWrite} />
      </div>
    );
  }

  if (params.get('view') === 'costs') {
    return (
      <div className="space-y-4">
        <ViewSwitch view="costs" onChange={setView} />
        <CostsPanel wsId={wsId} />
      </div>
    );
  }

  const list = endpoints.data ?? [];
  const noProviders = (providers.data ?? []).length === 0;
  return (
    <div className="space-y-8">
      <ViewSwitch view="endpoints" onChange={setView} />
      <p className="hint max-w-3xl">{t('subtitle')}</p>
      <ProvidersSection wsId={wsId} isAdmin={isAdmin} />
      <section aria-labelledby="llm-endpoints-h" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 id="llm-endpoints-h" className="text-base font-semibold">
              {t('endpoints.title')} <HelpTip id="workspace.llmEndpoint" />
            </h2>
            <p className="hint max-w-2xl">{t('endpoints.intro')}</p>
          </div>
          {canWrite && (
            <button
              type="button"
              className="btn-primary"
              disabled={noProviders}
              title={noProviders ? t('endpoints.needProvider') : undefined}
              onClick={() => setDialog({ endpoint: null })}
            >
              <Plus className="mr-1 inline h-4 w-4" aria-hidden />
              {t('endpoints.add')}
            </button>
          )}
        </div>
        {!canWrite && <p className="hint">{t('endpoints.readOnly')}</p>}
        {endpoints.isError && (
          <p role="alert" className="error">
            {errorMessage(endpoints.error)}
          </p>
        )}
        {endpoints.data && list.length === 0 && (
          <EmptyState icon={Plug} title={t('endpoints.emptyTitle')} description={t('endpoints.emptyBody')} />
        )}
        <ul className="space-y-2">
          {list.map((e) => (
            <EndpointRow
              key={e.id}
              e={e}
              canWrite={canWrite}
              onOpen={() => select(e.id)}
              onEdit={() => setDialog({ endpoint: e })}
              onDelete={() => setRemoving(e)}
            />
          ))}
        </ul>
      </section>
      <PricesSection wsId={wsId} isAdmin={isAdmin} />
      {dialog && providers.data && (
        <EndpointDialog
          key={dialog.endpoint?.id ?? 'new'}
          open
          onClose={() => setDialog(null)}
          wsId={wsId}
          config={config.data}
          providers={providers.data}
          endpoint={dialog.endpoint}
        />
      )}
      <ConfirmDialog
        open={!!removing}
        title={t('endpoints.deleteTitle')}
        body={t('endpoints.deleteBody')}
        confirmLabel={t('endpoints.delete')}
        pending={remove.isPending}
        error={remove.error ? errorMessage(remove.error) : undefined}
        onConfirm={() => removing && remove.mutate(removing)}
        onClose={() => {
          setRemoving(null);
          remove.reset();
        }}
      />
    </div>
  );
}
