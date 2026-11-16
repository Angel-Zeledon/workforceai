/**
 * /workspaces/:wsId/llm — configure the workspace's LLM provider.
 *
 * State-aware UI:
 *  - When a key is on file, the API-key field is hidden behind a
 *    "✓ Key on file" status pill with Rotate + Clear buttons. The form
 *    no longer renders a password input the user has to mentally parse
 *    as "leave blank to keep". This was the misleading bit in v1.
 *  - When no key is on file, an amber "no key on file — LLM features
 *    disabled" status appears above the form, and the API-key input is
 *    required.
 *
 * Backend contract:
 *  - GET  /workspaces/{id}/llm/settings -> includes `has_api_key`.
 *  - PUT  /workspaces/{id}/llm/settings -> PUT-merge; null api_key keeps existing.
 *  - DELETE /workspaces/{id}/llm/settings -> drops the row entirely (used by Clear).
 *  - POST /workspaces/{id}/llm/test-connection -> round-trip probe.
 */

import { Check, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { llmApi, workspacesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { LLMProviderName } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { formatInteger, formatRelativeTime } from '@/i18n/format';

type ProviderChoice = {
  value: LLMProviderName;
  /** Catalogue key (ns `settings`). */
  label:
    | 'llmSettings.providers.anthropic'
    | 'llmSettings.providers.openai'
    | 'llmSettings.providers.google'
    | 'llmSettings.providers.azureOpenai'
    | 'llmSettings.providers.ollama'
    | 'llmSettings.providers.customOpenaiCompatible';
  defaultModel: string;
  supported: boolean;
};

const PROVIDERS: ProviderChoice[] = [
  { value: 'anthropic', label: 'llmSettings.providers.anthropic', defaultModel: 'claude-sonnet-4-6', supported: true },
  { value: 'openai', label: 'llmSettings.providers.openai', defaultModel: 'gpt-4o-mini', supported: true },
  { value: 'google', label: 'llmSettings.providers.google', defaultModel: '', supported: false },
  { value: 'azure_openai', label: 'llmSettings.providers.azureOpenai', defaultModel: '', supported: false },
  { value: 'ollama', label: 'llmSettings.providers.ollama', defaultModel: '', supported: false },
  { value: 'custom_openai_compatible', label: 'llmSettings.providers.customOpenaiCompatible', defaultModel: '', supported: false },
];

export function LLMSettings() {
  const { t } = useTranslation('settings');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const qc = useQueryClient();

  const ws = useQuery({
    queryKey: ['workspaces', wsId],
    queryFn: () => workspacesApi.get(wsId),
    enabled: !!wsId,
  });
  const settings = useQuery({
    queryKey: ['llm', 'settings', wsId],
    queryFn: () => llmApi.getSettings(wsId),
    enabled: !!wsId,
  });

  // Form state. Seeds from loaded settings on first fetch.
  const [provider, setProvider] = useState<LLMProviderName>('anthropic');
  const [apiKey, setApiKey] = useState('');
  const [modelName, setModelName] = useState('claude-sonnet-4-6');
  const [baseUrl, setBaseUrl] = useState('');
  const [enabled, setEnabled] = useState(true);
  // When a key is stored, the password input is hidden. Rotate flips this on
  // and surfaces the input so the user can paste a replacement.
  const [rotating, setRotating] = useState(false);

  useEffect(() => {
    if (!settings.data) return;
    setProvider(settings.data.provider);
    setModelName(settings.data.model_name);
    setBaseUrl(settings.data.base_url ?? '');
    setEnabled(settings.data.enabled);
  }, [settings.data]);

  const save = useMutation({
    mutationFn: () =>
      llmApi.upsertSettings(wsId, {
        provider,
        model_name: modelName.trim(),
        api_key: apiKey.trim() || null,
        base_url: baseUrl.trim() || null,
        enabled,
      }),
    onSuccess: () => {
      setApiKey('');
      setRotating(false);
      qc.invalidateQueries({ queryKey: ['llm', 'settings', wsId] });
    },
  });

  const clear = useMutation({
    mutationFn: () => llmApi.deleteSettings(wsId),
    onSuccess: () => {
      setApiKey('');
      setRotating(false);
      qc.invalidateQueries({ queryKey: ['llm', 'settings', wsId] });
    },
  });

  const test = useMutation({
    mutationFn: () => llmApi.testConnection(wsId),
  });

  const stored = !!settings.data?.has_api_key;
  const providerSupported =
    PROVIDERS.find((p) => p.value === provider)?.supported ?? false;
  const needsKeyInput = !stored || rotating;
  const canSave =
    providerSupported &&
    modelName.trim().length > 0 &&
    (stored || apiKey.trim().length > 0) &&
    !save.isPending;

  return (
    <div className="space-y-5">
      <PageHeader
        title={t('llmSettings.title')}
        subtitle={t('llmSettings.subtitle')}
        breadcrumb={
          <nav className="text-xs text-ink-500 mb-2">
            <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-50">
              {t('items.workspaces', { ns: 'nav' })}
            </Link>
            <span className="mx-1">/</span>
            <Link to={`/workspaces/${wsId}`} className="hover:text-ink-900 dark:hover:text-ink-50">
              {ws.data?.name ?? '…'}
            </Link>
            <span className="mx-1">/</span>
            <span>{t('llmSettings.breadcrumb')}</span>
          </nav>
        }
      />

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
        <div className="space-y-4">
          {/* Status banner — always visible so user knows what state they're in. */}
          {settings.isLoading ? (
            <div className="rounded-md border border-ink-200 dark:border-ink-800 bg-ink-50 dark:bg-ink-950/40 px-3 py-2 text-sm text-ink-500">
              {t('llmSettings.loading')}
            </div>
          ) : stored ? (
            <div className="rounded-md border border-emerald-300/70 dark:border-emerald-700/40 bg-emerald-50 dark:bg-emerald-950/30 px-4 py-3 flex items-start gap-3">
              <CheckBadge />
              <div className="flex-1 min-w-0">
                <p className="text-sm font-medium text-emerald-900 dark:text-emerald-200">
                  {t('llmSettings.keyOnFile')}
                </p>
                <p className="mt-0.5 text-xs text-emerald-800 dark:text-emerald-300/80">
                  <Trans
                    t={t}
                    i18nKey="llmSettings.storedSummary"
                    values={{
                      provider: settings.data?.provider,
                      model: settings.data?.model_name,
                      when: settings.data?.created_at
                        ? formatRelativeTime(settings.data.created_at)
                        : t('llmSettings.unknownTime'),
                    }}
                    components={{ code: <code className="font-mono" /> }}
                  />
                  {!settings.data?.enabled && (
                    <>
                      {' '}
                      · <span className="font-medium text-amber-700 dark:text-amber-300">{t('llmSettings.disabled')}</span>
                    </>
                  )}
                </p>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  className="btn-secondary text-xs"
                  disabled={test.isPending}
                  onClick={() => test.mutate()}
                  title={t('llmSettings.testHint')}
                >
                  {test.isPending ? t('llmSettings.testing') : t('llmSettings.testConnection')}
                </button>
                <button
                  type="button"
                  className="btn-secondary text-xs"
                  onClick={() => setRotating((v) => !v)}
                  title={t('llmSettings.rotateHint')}
                >
                  {rotating ? t('llmSettings.cancelRotation') : t('llmSettings.rotateKey')}
                </button>
                <button
                  type="button"
                  className="btn-ghost text-xs text-danger-700 hover:text-danger-700 dark:text-danger-400 dark:hover:text-danger-400"
                  disabled={clear.isPending}
                  onClick={() => {
                    if (
                      window.confirm(t('llmSettings.clearConfirm'))
                    ) {
                      clear.mutate();
                    }
                  }}
                  title={t('llmSettings.clearHint')}
                >
                  {clear.isPending ? t('llmSettings.clearing') : t('llmSettings.clear')}
                </button>
              </div>
            </div>
          ) : (
            <div className="rounded-md border border-amber-300 dark:border-amber-700/50 bg-amber-50 dark:bg-amber-950/30 px-4 py-3 flex items-start gap-3">
              <WarnBadge />
              <div className="flex-1">
                <p className="text-sm font-medium text-amber-900 dark:text-amber-200">
                  {t('llmSettings.noKeyTitle')}
                </p>
                <p className="mt-0.5 text-xs text-amber-800 dark:text-amber-300/80">
                  {t('llmSettings.noKeyBody')}
                </p>
              </div>
            </div>
          )}

          {/* Test result, if any */}
          {test.data && (
            <div
              className={`rounded-md border px-3 py-2 text-sm ${
                test.data.ok
                  ? 'border-emerald-300 dark:border-emerald-700/40 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-200'
                  : 'border-danger-500/40 bg-danger-50 dark:bg-danger-500/15 text-danger-700 dark:text-danger-400'
              }`}
            >
              {test.data.ok ? (
                <Check className="mr-1 inline h-4 w-4" aria-hidden />
              ) : (
                <X className="mr-1 inline h-4 w-4" aria-hidden />
              )}
              {test.data.ok
                ? t('llmSettings.testOk', {
                    ms: formatInteger(test.data.latency_ms),
                    provider: test.data.provider,
                    model: test.data.model_name,
                  })
                : (test.data.error ?? t('llmSettings.testFailed'))}
            </div>
          )}
          {test.error && (
            <p className="error">{errorMessage(test.error)}</p>
          )}
          {clear.error && (
            <p className="error">{t('llmSettings.clearFailed', { error: errorMessage(clear.error) })}</p>
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (canSave) save.mutate();
          }}
          className="card space-y-5"
        >
          <div>
            <label className="field" htmlFor="provider">
              {t('llmSettings.providerLabel')} <span className="text-danger-700 dark:text-danger-400">*</span>
            </label>
            <select
              id="provider"
              className="input"
              value={provider}
              onChange={(e) => {
                const next = e.target.value as LLMProviderName;
                setProvider(next);
                const def = PROVIDERS.find((p) => p.value === next)?.defaultModel;
                if (def) setModelName(def);
              }}
            >
              {PROVIDERS.map((p) => (
                <option key={p.value} value={p.value} disabled={!p.supported}>
                  {p.supported ? t(p.label) : t('llmSettings.comingLater', { label: t(p.label) })}
                </option>
              ))}
            </select>
            <p className="hint mt-1">
              <Trans
                t={t}
                i18nKey="llmSettings.providerHint"
                components={{ code: <code className="font-mono" /> }}
              />
            </p>
          </div>

          <div>
            <label className="field" htmlFor="model">
              {t('llmSettings.modelLabel')} <span className="text-danger-700 dark:text-danger-400">*</span>
            </label>
            <input
              id="model"
              className="input"
              value={modelName}
              onChange={(e) => setModelName(e.target.value)}
              placeholder={provider === 'anthropic' ? 'claude-sonnet-4-6' : 'gpt-4o-mini'}
              required
            />
          </div>

          {needsKeyInput ? (
            <div>
              <label className="field" htmlFor="apikey">
                {rotating ? t('llmSettings.newApiKeyLabel') : t('llmSettings.apiKeyLabel')}{' '}
                <span className="text-danger-700 dark:text-danger-400">*</span>
              </label>
              <input
                id="apikey"
                className="input font-mono"
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={provider === 'anthropic' ? 'sk-ant-…' : 'sk-…'}
                autoComplete="off"
                autoFocus={rotating}
                required
              />
              <p className="hint mt-1">
                <Trans
                  t={t}
                  i18nKey="llmSettings.apiKeyHint"
                  components={{ code: <code className="font-mono" /> }}
                />
              </p>
            </div>
          ) : (
            <div className="rounded-md border border-dashed border-ink-200 dark:border-ink-700 px-3 py-2 text-xs text-ink-500 flex items-center gap-2">
              <LockIcon />
              <span>
                <Trans t={t} i18nKey="llmSettings.keyHidden" components={{ strong: <strong /> }} />
              </span>
            </div>
          )}

          <div>
            <label className="field" htmlFor="baseurl">
              {t('llmSettings.baseUrlLabel')}
            </label>
            <input
              id="baseurl"
              className="input"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder={t('llmSettings.baseUrlPlaceholder')}
            />
            <p className="hint mt-1">
              <Trans
                t={t}
                i18nKey="llmSettings.baseUrlHint"
                components={{ strong: <strong />, code: <code className="font-mono" /> }}
              />
            </p>
          </div>

          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-ink-200 bg-white text-accent-500 dark:border-ink-700 dark:bg-ink-900"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />
            <span className="text-sm text-ink-900 dark:text-ink-50">{t('llmSettings.enabled')}</span>
          </label>

          {save.error && <p className="error">{errorMessage(save.error)}</p>}

          <div className="flex items-center justify-end gap-2">
            <button type="submit" className="btn-primary" disabled={!canSave}>
              {save.isPending
                ? t('states.saving', { ns: 'common' })
                : stored
                  ? t('llmSettings.saveChanges')
                  : t('actions.save', { ns: 'common' })}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

// ─── Icons ───────────────────────────────────────────────────────────

function CheckBadge() {
  return (
    <span className="h-6 w-6 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 flex items-center justify-center shrink-0 mt-0.5">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
           strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <path d="M20 6L9 17l-5-5" />
      </svg>
    </span>
  );
}

function WarnBadge() {
  return (
    <span className="h-6 w-6 rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300 flex items-center justify-center shrink-0 mt-0.5">
      <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
           strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <path d="M12 9v4 M12 17h.01 M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z" />
      </svg>
    </span>
  );
}

function LockIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor"
         strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <rect x="3" y="11" width="18" height="11" rx="2" />
      <path d="M7 11V7a5 5 0 0 1 10 0v4" />
    </svg>
  );
}
