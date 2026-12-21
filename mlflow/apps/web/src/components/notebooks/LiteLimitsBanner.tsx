/**
 * "Browser notebooks: limits" — what the lite (in-browser) backend can not do,
 * plus a one-time, short-lived read key for reaching the API from a notebook.
 */

import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { notebookServersApi } from '@/api/notebookServers';
import { Button } from '@/components/ui/Button';
import { formatDateTime } from '@/i18n/format';
import { copyText } from '@/lib/copyText';

export function LiteLimitsBanner({ workspaceId, sampleMb }: { workspaceId: string; sampleMb: number }) {
  const { t } = useTranslation('nbservers');
  const [copied, setCopied] = useState(false);
  const mint = useMutation({ mutationFn: () => notebookServersApi.liteKey(workspaceId) });

  const snippet = mint.data
    ? `import mlflow_es_lite as mlflow_es\nmlflow_es.connect(api_url="${window.location.origin}/api", key="${mint.data.key}")\ndf = mlflow_es.load_dataset("<name>")`
    : '';

  return (
    <section className="card space-y-2 text-sm" aria-label={t('lite.title')}>
      <h2 className="text-base font-semibold">{t('lite.title')}</h2>
      <ul className="list-disc space-y-0.5 pl-5 text-ink-600 dark:text-ink-300">
        <li>{t('lite.noEngine')}</li>
        <li>{t('lite.noGpu')}</li>
        <li>{t('lite.noBackground')}</li>
        <li>{t('lite.sample', { mb: sampleMb })}</li>
        <li>{t('lite.apiKey')}</li>
      </ul>
      {!mint.data && (
        <Button disabled={mint.isPending} onClick={() => mint.mutate()}>
          {t('lite.createKey')}
        </Button>
      )}
      {mint.isError && (
        <p role="alert" className="text-danger-700 dark:text-danger-400">
          {errorMessage(mint.error)}
        </p>
      )}
      {mint.data && (
        <div className="space-y-1">
          <p className="text-xs text-ink-500 dark:text-ink-400">
            {t('lite.keyOnce', { when: formatDateTime(mint.data.expires_at) })}
          </p>
          <pre data-testid="lite-snippet" className="overflow-x-auto rounded bg-ink-100 p-2 font-mono text-xs dark:bg-ink-800">
            {snippet}
          </pre>
          <Button
            onClick={async () => {
              setCopied(await copyText(snippet));
            }}
          >
            {copied ? t('lite.copied') : t('lite.copy')}
          </Button>
        </div>
      )}
    </section>
  );
}
