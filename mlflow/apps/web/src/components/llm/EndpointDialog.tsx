import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { readNumber, readWhole } from '@/lib/numberText';
import { llmApi } from '@/api/llmEndpoints';
import type { LlmConfig, LlmEndpoint, LlmEndpointWrite, LlmProvider } from '@/api/llmEndpoints';

export interface EndpointDialogProps {
  open: boolean;
  onClose: () => void;
  wsId: string;
  config: LlmConfig;
  providers: LlmProvider[];
  /** Edit mode when set. */
  endpoint?: LlmEndpoint | null;
}

export function EndpointDialog({
  open,
  onClose,
  wsId,
  config,
  providers,
  endpoint,
}: EndpointDialogProps) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const caps = config.plan_caps;
  const [name, setName] = useState(endpoint?.name ?? '');
  const [provider, setProvider] = useState(endpoint?.primary_provider_id ?? providers[0]?.id ?? '');
  const [model, setModel] = useState(endpoint?.primary_model ?? '');
  const [fbProvider, setFbProvider] = useState(endpoint?.fallback_provider_id ?? '');
  const [fbModel, setFbModel] = useState(endpoint?.fallback_model ?? '');
  const [budget, setBudget] = useState(
    endpoint?.monthly_budget_usd != null ? String(endpoint.monthly_budget_usd) : caps ? '1' : '',
  );
  const [maxTokens, setMaxTokens] = useState(String(endpoint?.max_output_tokens ?? 1024));
  const [rate, setRate] = useState(
    endpoint?.rate_limit_per_min != null ? String(endpoint.rate_limit_per_min) : caps ? '10' : '',
  );
  const [enabled, setEnabled] = useState(endpoint?.enabled ?? true);

  const save = useMutation({
    mutationFn: async () => {
      const monthlyBudget = readNumber(budget, t('endpoints.budget'));
      const perMinute = readWhole(rate, t('endpoints.rate'));
      const body: LlmEndpointWrite = {
        primary_provider_id: provider,
        primary_model: model.trim(),
        fallback_provider_id: fbProvider || null,
        fallback_model: fbProvider ? fbModel.trim() || null : null,
        monthly_budget_usd: monthlyBudget,
        max_output_tokens: readWhole(maxTokens, t('endpoints.maxTokens')) ?? 1024,
        rate_limit_per_min: perMinute,
        enabled,
      };
      if (endpoint) {
        return llmApi.updateEndpoint(endpoint.id, {
          ...body,
          clear_fallback: !fbProvider,
          clear_budget: monthlyBudget === null,
          clear_rate_limit: perMinute === null,
        });
      }
      return llmApi.createEndpoint(wsId, { ...body, name: name.trim() });
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['llm-endpoints', wsId] });
      onClose();
    },
  });

  const canSave =
    (!!endpoint || name.trim().length > 0) &&
    !!provider &&
    model.trim().length > 0 &&
    (!fbProvider || fbModel.trim().length > 0) &&
    !save.isPending;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={endpoint ? t('endpoints.dialogEdit') : t('endpoints.dialogNew')}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('endpoints.cancel')}
          </button>
          <button type="submit" form="llm-endpoint-form" className="btn-primary" disabled={!canSave}>
            {endpoint ? t('endpoints.save') : t('endpoints.create')}
          </button>
        </>
      }
    >
      <form
        id="llm-endpoint-form"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSave) save.mutate();
        }}
      >
        {caps && (
          <p role="note" className="hint">
            {t('endpoints.capNote', {
              endpoints: caps.max_endpoints,
              budget: caps.max_budget_usd,
              tokens: caps.max_output_tokens,
              rate: caps.max_rate_per_min,
            })}
          </p>
        )}
        <div>
          <span className="inline-flex items-center gap-1"><label htmlFor="llm-e-name" className="label">
            {t('endpoints.name')}</label><HelpTip id="workspace.llmEndpoint" /></span>
          <input
            id="llm-e-name"
            className="input font-mono"
            value={name}
            disabled={!!endpoint}
            maxLength={63}
            autoComplete="off"
            spellCheck={false}
            onChange={(e) => setName(e.target.value.toLowerCase())}
            required
          />
          <p className="hint mt-1">{t('endpoints.nameHint')}</p>
        </div>

        <fieldset className="m-0 grid min-w-0 gap-3 border-0 p-0 sm:grid-cols-2">
          <legend className="label mb-1.5">{t('endpoints.primary')}</legend>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-e-prov" className="label">
              {t('endpoints.provider')}
            </label>
              <HelpTip id="workspace.llmProvider" />
            </div>
            <select
              id="llm-e-prov"
              className="input"
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
            >
              {providers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-e-model" className="label">
              {t('endpoints.model')}
            </label>
              <HelpTip id="workspace.llmModel" />
            </div>
            <input
              id="llm-e-model"
              className="input font-mono"
              value={model}
              autoComplete="off"
              spellCheck={false}
              placeholder="gpt-4o-mini"
              onChange={(e) => setModel(e.target.value)}
              required
            />
          </div>
        </fieldset>

        <fieldset className="m-0 grid min-w-0 gap-3 border-0 p-0 sm:grid-cols-2">
          <legend className="label mb-1.5">
            {t('endpoints.fallback')} <HelpTip id="workspace.llmFallback" />
          </legend>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-e-fprov" className="label">
              {t('endpoints.provider')}
            </label>
              <HelpTip id="workspace.llmProvider" />
            </div>
            <select
              id="llm-e-fprov"
              className="input"
              value={fbProvider}
              onChange={(e) => setFbProvider(e.target.value)}
            >
              <option value="">{t('endpoints.noFallback')}</option>
              {providers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-e-fmodel" className="label">
              {t('endpoints.model')}
            </label>
              <HelpTip id="workspace.llmModel" />
            </div>
            <input
              id="llm-e-fmodel"
              className="input font-mono"
              value={fbModel}
              disabled={!fbProvider}
              autoComplete="off"
              spellCheck={false}
              onChange={(e) => setFbModel(e.target.value)}
            />
          </div>
          <p className="hint sm:col-span-2">{t('endpoints.fallbackHint')}</p>
        </fieldset>

        <div className="grid gap-3 sm:grid-cols-3">
          <div>
            <span className="inline-flex items-center gap-1"><label htmlFor="llm-e-budget" className="label">
              {t('endpoints.budget')}</label><HelpTip id="workspace.llmBudget" /></span>
            <input
              id="llm-e-budget"
              className="input"
              inputMode="decimal"
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-e-tokens" className="label">
              {t('endpoints.maxTokens')}
            </label>
              <HelpTip id="deploy.llmMaxTokens" />
            </div>
            <input
              id="llm-e-tokens"
              className="input"
              inputMode="numeric"
              value={maxTokens}
              onChange={(e) => setMaxTokens(e.target.value)}
            />
          </div>
          <div>
            <div className="flex items-center gap-1">
              <label htmlFor="llm-e-rate" className="label">
              {t('endpoints.rate')}
            </label>
              <HelpTip id="deploy.llmRate" />
            </div>
            <input
              id="llm-e-rate"
              className="input"
              inputMode="numeric"
              value={rate}
              onChange={(e) => setRate(e.target.value)}
            />
          </div>
          <p className="hint sm:col-span-3">
            {t('endpoints.budgetHint')} {t('endpoints.rateHint')}
          </p>
        </div>

        <div className="flex items-center gap-1">
          <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          {t('endpoints.enabled')}
        </label>
          <HelpTip id="deploy.llmEnabled" />
        </div>

        {save.error && (
          <p role="alert" className="error">
            {errorMessage(save.error)}
          </p>
        )}
      </form>
    </Dialog>
  );
}
