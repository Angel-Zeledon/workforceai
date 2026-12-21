import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Check, Copy, TriangleAlert, X } from 'lucide-react';
import { Dialog } from '@/components/Dialog';
import { HelpTip } from '@/components/ui/HelpTip';
import { errorMessage } from '@/api/client';
import { llmApi } from '@/api/llmEndpoints';
import type { LlmConfig, LlmPreset, LlmProvider, LlmProviderTestResult } from '@/api/llmEndpoints';
import { formatInteger } from '@/i18n/format';
import { copyText } from '@/lib/copyText';

const FIX_REASONS = [
  'unreachable',
  'blocked_address',
  'dns',
  'connect',
  'timeout',
  'tls',
  'unauthorized',
  'not_found',
  'rate_limited',
  'server_error',
  'redirect',
  'bad_response',
] as const;
type FixReason = (typeof FIX_REASONS)[number];

const GUIDE_KINDS = ['ollama', 'lmstudio', 'vllm', 'llamacpp', 'litellm', 'runpod', 'custom'] as const;
type GuideKind = (typeof GUIDE_KINDS)[number];
const PRESET_KINDS = [
  'openai',
  'anthropic',
  'gemini',
  'deepseek',
  'ollama',
  'lmstudio',
  'vllm',
  'llamacpp',
  'litellm',
  'runpod',
  'custom',
] as const;
type PresetKind = (typeof PRESET_KINDS)[number];

const isPreset = (k: string): k is PresetKind => (PRESET_KINDS as readonly string[]).includes(k);
const isGuide = (k: string): k is GuideKind => (GUIDE_KINDS as readonly string[]).includes(k);
const isFix = (r: string | null): r is FixReason =>
  r !== null && (FIX_REASONS as readonly string[]).includes(r);

/** The result of a connection test, with what to fix. */
export function TestResult({ result }: { result: LlmProviderTestResult }) {
  const { t } = useTranslation('llm');
  if (result.ok) {
    return (
      <div
        role="status"
        className="rounded-md border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-700/40 dark:bg-emerald-950/30 dark:text-emerald-200"
      >
        <Check className="mr-1 inline h-4 w-4" aria-hidden />
        {result.models.length > 0
          ? t('providers.testOk', { ms: formatInteger(result.latency_ms), count: result.models.length })
          : t('providers.testOkNoList', { ms: formatInteger(result.latency_ms) })}
        {result.models.length > 0 && (
          <p className="mt-1 break-words text-xs" data-i18n-ignore>
            {t('providers.modelsSeen', { list: result.models.slice(0, 8).join(', ') })}
          </p>
        )}
      </div>
    );
  }
  return (
    <div
      role="alert"
      className="rounded-md border border-danger-500/40 bg-danger-50 px-3 py-2 text-sm text-danger-700 dark:bg-danger-500/15 dark:text-danger-400"
    >
      <X className="mr-1 inline h-4 w-4" aria-hidden />
      {isFix(result.reason) ? t(`providers.fix.${result.reason}`) : t('providers.fix.bad_response')}
    </div>
  );
}

function CopyBlock({ text }: { text: string }) {
  const { t } = useTranslation('llm');
  const [copied, setCopied] = useState(false);
  return (
    <div className="relative">
      <pre
        data-i18n-ignore
        className="overflow-x-auto whitespace-pre-wrap break-words rounded-md bg-ink-100 p-3 pr-20 font-mono text-xs dark:bg-ink-900"
      >
        {text}
      </pre>
      <button
        type="button"
        className="btn-secondary absolute right-2 top-2 text-xs"
        onClick={() => {
          void copyText(text).then(setCopied);
        }}
      >
        <Copy className="mr-1 inline h-3 w-3" aria-hidden />
        {copied ? t('providers.guide.copied') : t('providers.guide.copy')}
      </button>
    </div>
  );
}

export interface ProviderDialogProps {
  open: boolean;
  onClose: () => void;
  wsId: string;
  config: LlmConfig;
  /** Edit mode when set. */
  provider?: LlmProvider | null;
}

export function ProviderDialog({ open, onClose, wsId, config, provider }: ProviderDialogProps) {
  const { t } = useTranslation('llm');
  const qc = useQueryClient();
  const editing = !!provider;
  const first: LlmPreset | undefined = config.presets[0];
  const [kind, setKind] = useState(provider?.kind ?? first?.kind ?? 'openai');
  const preset = config.presets.find((p) => p.kind === kind);
  const [name, setName] = useState(provider?.name ?? '');
  const [baseUrl, setBaseUrl] = useState(provider?.base_url ?? preset?.base_url ?? '');
  const [apiKey, setApiKey] = useState('');
  const [result, setResult] = useState<LlmProviderTestResult | null>(null);

  const pick = (p: LlmPreset) => {
    setKind(p.kind);
    setBaseUrl(p.base_url);
    setResult(null);
  };

  const test = useMutation({
    mutationFn: () =>
      llmApi.testProvider(wsId, {
        provider_id: provider?.id,
        kind,
        base_url: baseUrl.trim() || undefined,
        api_key: apiKey || undefined,
      }),
    onSuccess: setResult,
  });
  const save = useMutation({
    mutationFn: () =>
      provider
        ? llmApi.updateProvider(provider.id, {
            name: name.trim(),
            base_url: baseUrl.trim(),
            ...(apiKey ? { api_key: apiKey } : {}),
          })
        : llmApi.createProvider(wsId, {
            name: name.trim(),
            kind,
            base_url: baseUrl.trim() || undefined,
            api_key: apiKey || undefined,
          }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['llm-providers', wsId] });
      onClose();
    },
  });

  const canSave = name.trim().length > 0 && baseUrl.trim().length > 0 && !save.isPending;
  const localHint = preset?.local ?? false;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title={editing ? t('providers.edit') : t('providers.dialogTitle')}
      footer={
        <>
          <button type="button" className="btn-secondary" onClick={onClose}>
            {t('providers.cancel')}
          </button>
          <button
            type="button"
            className="btn-secondary"
            disabled={test.isPending || !baseUrl.trim()}
            onClick={() => test.mutate()}
          >
            {test.isPending ? t('providers.testing') : t('providers.test')}
          </button>
          <button type="submit" form="llm-provider-form" className="btn-primary" disabled={!canSave}>
            {t('providers.save')}
          </button>
        </>
      }
    >
      <form
        id="llm-provider-form"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (canSave) save.mutate();
        }}
      >
        {!editing && (
          <fieldset className="m-0 min-w-0 border-0 p-0">
            <legend className="label mb-1.5">
              {t('providers.pickKind')} <HelpTip id="workspace.llmProvider" />
            </legend>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {config.presets.map((p) => (
                <label
                  key={p.kind}
                  className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm focus-within:ring-2 focus-within:ring-accent-500 ${
                    kind === p.kind
                      ? 'border-accent-600 bg-accent-50 dark:bg-accent-950/30'
                      : 'border-ink-200 dark:border-ink-800'
                  }`}
                >
                  <input
                    type="radio"
                    name="llm-kind"
                    className="sr-only"
                    checked={kind === p.kind}
                    onChange={() => pick(p)}
                  />
                  <span>{isPreset(p.kind) ? t(`providers.presets.${p.kind}`) : p.label}</span>
                </label>
              ))}
            </div>
          </fieldset>
        )}

        {localHint && (
          <p
            role="note"
            className="flex gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-700/50 dark:bg-amber-950/30 dark:text-amber-200"
          >
            <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
            {config.allow_private ? t('providers.localSelf') : t('providers.localHosted')}
          </p>
        )}
        {isGuide(kind) && (
          <div className="space-y-1.5">
            <p className="text-xs font-medium text-ink-600 dark:text-ink-300">{t('providers.guide.title')}</p>
            <CopyBlock text={t(`providers.guide.${kind}`)} />
          </div>
        )}

        <div>
          <div className="flex items-center gap-1">
            <label htmlFor="llm-p-name" className="label">
            {t('providers.name')}
          </label>
            <HelpTip id="deploy.llmProviderName" />
          </div>
          <input
            id="llm-p-name"
            className="input"
            value={name}
            maxLength={64}
            placeholder={t('providers.namePlaceholder')}
            onChange={(e) => setName(e.target.value)}
            required
          />
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor="llm-p-url" className="label">
            {t('providers.baseUrl')}
          </label>
            <HelpTip id="workspace.llmBaseUrl" />
          </div>
          <input
            id="llm-p-url"
            className="input font-mono"
            value={baseUrl}
            inputMode="url"
            autoComplete="off"
            spellCheck={false}
            onChange={(e) => setBaseUrl(e.target.value)}
            required
          />
          <p className="hint mt-1">{t('providers.baseUrlHint')}</p>
        </div>
        <div>
          <div className="flex items-center gap-1">
            <label htmlFor="llm-p-key" className="label">
            {preset?.needs_key === false ? t('providers.apiKeyOptional') : t('providers.apiKey')}
          </label>
            <HelpTip id="workspace.llmApiKey" />
          </div>
          <input
            id="llm-p-key"
            className="input font-mono"
            type="password"
            autoComplete="new-password"
            value={apiKey}
            placeholder={provider?.has_api_key ? t('providers.apiKeyKeep') : ''}
            onChange={(e) => setApiKey(e.target.value)}
          />
        </div>

        {result && <TestResult result={result} />}
        {test.error && (
          <p role="alert" className="error">
            {errorMessage(test.error)}
          </p>
        )}
        {save.error && (
          <p role="alert" className="error">
            {errorMessage(save.error)}
          </p>
        )}
      </form>
    </Dialog>
  );
}
