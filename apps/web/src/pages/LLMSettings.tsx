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

import { HelpTip } from '@/components/ui/HelpTip';
import { Check, Lock, TriangleAlert, X } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { Trans, useTranslation } from 'react-i18next';
import { llmApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { LLMProviderName } from '@/api/types';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { AdvancedSection } from '@/components/ui/AdvancedSection';
import { Dialog } from '@/components/Dialog';
import { llmSettingsKey, useLlmSettings } from '@/hooks/useLlmSettings';
import { useWorkspaceAccess } from '@/hooks/useWorkspaceAccess';
import { formatInteger, formatRelativeTime } from '@/i18n/format';
import { llmFixKind } from '@/pages/llmTestHint';
import { HelpLabel } from '@/components/workspace/HelpLabel';
import { ErrorBanner } from '@/components/ui/ErrorBanner';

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

  const settings = useLlmSettings(wsId);
  // Saving, rotating and clearing are admin-only on the API; everyone else
  // sees the current state read-only.
  const { isAdmin, canWrite } = useWorkspaceAccess(wsId);
  const [confirmingClear, setConfirmingClear] = useState(false);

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
      qc.invalidateQueries({ queryKey: llmSettingsKey(wsId) });
    },
  });

  const clear = useMutation({
    mutationFn: () => llmApi.deleteSettings(wsId),
    onSuccess: () => {
      setApiKey('');
      setRotating(false);
      setConfirmingClear(false);
      qc.invalidateQueries({ queryKey: llmSettingsKey(wsId) });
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
    isAdmin &&
    providerSupported &&
    modelName.trim().length > 0 &&
    (stored || apiKey.trim().length > 0) &&
    !save.isPending;

  return (
    <div className="space-y-5">
      <SectionHeader title={t('llmSettings.title')} description={t('llmSettings.subtitle')} />

      <div className="grid grid-cols-1 items-start gap-6 2xl:grid-cols-2">
        <div className="space-y-4">
          {/* Status banner — always visible so user knows what state they're in. */}
          {settings.isLoading ? (
            <div className="rounded-md border border-ink-200 dark:border-ink-800 bg-ink-50 dark:bg-ink-950/40 px-3 py-2 text-sm text-ink-500 dark:text-ink-400">
              {t('llmSettings.loading')}
            </div>
          ) : stored ? (
            <div className="rounded-md border border-emerald-300/70 dark:border-emerald-700/40 bg-emerald-50 dark:bg-emerald-950/30 px-4 py-3 flex items-start gap-3">
              <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-300">
                <Check className="h-3.5 w-3.5" strokeWidth={2.5} aria-hidden />
              </span>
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
                {canWrite && (
                  <button
                    type="button"
                    className="btn-secondary text-xs"
                    disabled={test.isPending || !settings.data?.enabled}
                    onClick={() => test.mutate()}
                    title={
                      settings.data?.enabled
                        ? t('llmSettings.testHint')
                        : t('llmSettings.testDisabledHint')
                    }
                  >
                    {test.isPending ? t('llmSettings.testing') : t('llmSettings.testConnection')}
                  </button>
                )}
                {isAdmin && (
                  <>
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
                      onClick={() => setConfirmingClear(true)}
                      title={t('llmSettings.clearHint')}
                    >
                      {clear.isPending ? t('llmSettings.clearing') : t('llmSettings.clear')}
                    </button>
                  </>
                )}
              </div>
            </div>
          ) : (
            <div className="rounded-md border border-amber-300 dark:border-amber-700/50 bg-amber-50 dark:bg-amber-950/30 px-4 py-3 flex items-start gap-3">
              <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-amber-500/15 text-amber-700 dark:text-amber-300">
                <TriangleAlert className="h-3.5 w-3.5" strokeWidth={2.5} aria-hidden />
              </span>
              <div className="flex-1">
                <p className="text-sm font-medium text-amber-900 dark:text-amber-200">
                  {t('llmSettings.noKeyTitle')}
                </p>
                <p className="mt-0.5 text-xs text-amber-800 dark:text-amber-300/80">
                  {isAdmin ? t('llmSettings.noKeyBody') : t('llmSettings.noKeyBodyMember')}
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
                : (
                    <>
                      <span>{t(`llmSettings.testFix.${llmFixKind(test.data.error)}`)}</span>
                      {test.data.error && (
                        <details className="mt-1 text-xs">
                          <summary className="cursor-pointer">{t('app.crash.details', { ns: 'common' })}</summary>
                          <pre data-i18n-ignore className="mt-1 whitespace-pre-wrap break-words font-mono">
                            {test.data.error}
                          </pre>
                        </details>
                      )}
                    </>
                  )}
            </div>
          )}
          {test.error && (
            <ErrorBanner error={test.error} />
          )}
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (canSave && !save.isPending) save.mutate();
          }}
          className="card space-y-5"
        >
          {!isAdmin && !settings.isLoading && (
            <p
              className="rounded-md border border-ink-200 bg-ink-50 px-3 py-2 text-xs text-ink-600 dark:border-ink-800 dark:bg-ink-950/40 dark:text-ink-300"
              role="note"
            >
              {t('llmSettings.adminOnly')}
            </p>
          )}
          <fieldset disabled={!isAdmin} className="m-0 min-w-0 space-y-5 border-0 p-0">
          <div>
            <HelpLabel htmlFor="provider" help="workspace.llmProvider">
              {t('llmSettings.providerLabel')} <span className="text-danger-700 dark:text-danger-400">*</span>
            </HelpLabel>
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
            <HelpLabel htmlFor="model" help="workspace.llmModel">
              {t('llmSettings.modelLabel')} <span className="text-danger-700 dark:text-danger-400">*</span>
            </HelpLabel>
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
              <HelpLabel htmlFor="apikey" help="workspace.llmApiKey">
                {rotating ? t('llmSettings.newApiKeyLabel') : t('llmSettings.apiKeyLabel')}{' '}
                <span className="text-danger-700 dark:text-danger-400">*</span>
              </HelpLabel>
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
              <Lock className="h-3.5 w-3.5 shrink-0" aria-hidden />
              <span>
                <Trans t={t} i18nKey="llmSettings.keyHidden" components={{ strong: <strong /> }} />
              </span>
            </div>
          )}

          <AdvancedSection formId="llm-settings" hint={t('llmSettings.advancedHint')}>
            <div>
              <HelpLabel htmlFor="baseurl" help="workspace.llmBaseUrl">
                {t('llmSettings.baseUrlLabel')}
              </HelpLabel>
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
          </AdvancedSection>

          <div className="flex items-center gap-1">
            <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              className="h-4 w-4 rounded border-ink-200 bg-white text-accent-500 dark:border-ink-700 dark:bg-ink-900"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />
            <span className="text-sm text-ink-900 dark:text-ink-50">{t('llmSettings.enabled')}</span>
          </label>
            <HelpTip id="deploy.llmEnabled" />
          </div>

          {save.error && <ErrorBanner error={save.error} />}

          {isAdmin && (
            <div className="flex items-center justify-end gap-2">
              <button type="submit" className="btn-primary" disabled={!canSave}>
                {save.isPending
                  ? t('states.saving', { ns: 'common' })
                  : stored
                    ? t('llmSettings.saveChanges')
                    : t('actions.save', { ns: 'common' })}
              </button>
            </div>
          )}
          </fieldset>
        </form>

        <Dialog
          open={confirmingClear}
          onClose={() => setConfirmingClear(false)}
          title={t('llmSettings.clearTitle')}
          description={t('llmSettings.clearConfirm')}
          size="sm"
          footer={
            <>
              <button type="button" className="btn-secondary" onClick={() => setConfirmingClear(false)}>
                {t('actions.cancel', { ns: 'common' })}
              </button>
              <button
                type="button"
                className="btn-danger"
                disabled={clear.isPending}
                onClick={() => clear.mutate()}
              >
                {clear.isPending ? t('llmSettings.clearing') : t('llmSettings.clear')}
              </button>
            </>
          }
        >
          {clear.error ? (
            <p className="error" role="alert">
              {t('llmSettings.clearFailed', { error: errorMessage(clear.error) })}
            </p>
          ) : null}
        </Dialog>
      </div>
    </div>
  );
}
