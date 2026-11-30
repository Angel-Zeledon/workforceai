import { WithHelp } from '@/components/ui/HelpTip';
import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ExternalLink, KeyRound, Plug } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { apiKeysApi, deploymentsApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { CopyField } from '@/components/deploy/CopyField';
import { modelSummary } from '@/components/deploy/modelIdentity';
import { buildSnippets, isImageEndpoint, needsKey, type SnippetLang } from '@/components/deploy/endpoint.helpers';

const LANGS: SnippetLang[] = ['curl', 'python', 'javascript'];

/**
 * "Use this endpoint": the one stable public URL of a deployment, how to
 * authenticate for its access mode, and copy-paste snippets with a payload
 * built from the model's real feature columns.
 */
export function UseEndpointCard({
  deploymentId,
  slug,
  urlOnly = false,
}: {
  deploymentId: string;
  slug: string;
  /** Test tab: just the URL, no snippets. */
  urlOnly?: boolean;
}) {
  const { t } = useTranslation('deploy');
  const { t: ti } = useTranslation('images');
  const qc = useQueryClient();
  const [lang, setLang] = useState<SnippetLang>('curl');
  const [newKey, setNewKey] = useState<string | null>(null);

  const info = useQuery({
    queryKey: ['deployments', deploymentId, 'endpoint'],
    queryFn: () => deploymentsApi.endpoint(deploymentId),
  });

  const createKey = useMutation({
    mutationFn: () => apiKeysApi.create({ name: `endpoint: ${slug}`, scopes: ['predict'] }),
    onSuccess: (resp) => {
      setNewKey(resp.token);
      void qc.invalidateQueries({ queryKey: ['api-keys'] });
    },
  });

  const d = info.data;
  const header = (
    <>
      <Plug className="h-4 w-4 text-ink-500" aria-hidden />
      <WithHelp id="deploy.useEndpoint">{t('endpoint.title')}</WithHelp>
    </>
  );

  if (!d) {
    return (
      <Card header={header}>
        {info.error ? (
          <p className="error">{errorMessage(info.error)}</p>
        ) : (
          <p className="hint">{t('states.loading', { ns: 'common' })}</p>
        )}
      </Card>
    );
  }

  const snippets = buildSnippets(d, newKey);
  const image = isImageEndpoint(d);

  return (
    <Card header={header}>
      <div className="space-y-4">
        {d.model && (
          <p className="text-[13px] text-ink-700 dark:text-ink-200" data-testid="endpoint-model">
            {t('model.serves', { summary: modelSummary(t, d.model) })}
          </p>
        )}
        {image && d.classes && d.classes.length > 0 && (
          <p className="text-[13px] text-ink-700 dark:text-ink-200" data-testid="endpoint-classes">
            {ti('endpoint.classes', { count: d.classes.length, list: d.classes.join(', ') })}
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-[6rem_minmax(0,1fr)]">
          <div>
            <span className="mb-1 block text-[12px] font-medium text-ink-600 dark:text-ink-300">
              {t('endpoint.method')}
            </span>
            <span
              data-i18n-ignore
              className="inline-block rounded-lg border border-ink-200 bg-ink-50 px-2.5 py-1.5 font-mono text-[12px] dark:border-ink-700 dark:bg-ink-950">
              {d.method}
            </span>
          </div>
          <CopyField label={t('endpoint.url')} value={d.url} />
        </div>

        {!urlOnly && (
          <>
            <div className="space-y-1">
              <p className="text-[13px] text-ink-700 dark:text-ink-200">
                {t(`endpoint.auth.${d.auth_mode}`)}
              </p>
              <p className="hint">{d.cors ? t('endpoint.cors') : t('endpoint.noCors')}</p>
            </div>

            {needsKey(d) && (
              <div className="space-y-2">
                {newKey ? (
                  <>
                    <CopyField label={t('endpoint.newKey')} value={newKey} />
                    <p className="hint">{t('endpoint.newKeyOnce')}</p>
                  </>
                ) : (
                  <Button
                    icon={KeyRound}
                    onClick={() => createKey.mutate()}
                    disabled={createKey.isPending}
                  >
                    {createKey.isPending ? t('endpoint.creatingKey') : t('endpoint.createKey')}
                  </Button>
                )}
                {createKey.error && <p className="error">{errorMessage(createKey.error)}</p>}
              </div>
            )}

            <div>
              <div role="tablist" aria-label={t('endpoint.snippetsAria')} className="mb-2 flex gap-1.5">
                {LANGS.map((l) => (
                  <button
                    key={l}
                    type="button"
                    role="tab"
                    aria-selected={lang === l}
                    onClick={() => setLang(l)}
                    className={`rounded-lg px-2.5 py-1 text-[12px] font-medium ${
                      lang === l
                        ? 'bg-accent-600 text-white'
                        : 'bg-ink-100 text-ink-700 hover:bg-ink-200 dark:bg-ink-800 dark:text-ink-200'
                    }`}
                  >
                    {t(`endpoint.lang.${l}`)}
                  </button>
                ))}
              </div>
              <CopyField label={t(`endpoint.lang.${lang}`)} value={snippets[lang]} multiline />
              {image ? (
                <p className="hint mt-2" data-testid="image-payload-note">
                  {ti('endpoint.payload', {
                    max: d.image_limits?.max_images ?? 1,
                    mb: d.image_limits?.max_image_mb ?? 8,
                    formats: (d.image_limits?.formats ?? ['jpg', 'png', 'webp']).join(', '),
                  })}
                </p>
              ) : (
                <>
                  <p className="hint mt-2">
                    {d.columns.length > 0 ? t('endpoint.payloadFromSchema') : t('endpoint.payloadNoSchema')}
                  </p>
                  <p className="hint mt-1" data-testid="send-original-note">
                    {t('endpoint.sendOriginal')}
                  </p>
                </>
              )}
            </div>

            <div className="flex flex-wrap gap-4 text-[13px]">
              <a
                href={d.docs_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-accent-600 hover:underline dark:text-accent-400"
              >
                {t('endpoint.docs')}
                <ExternalLink className="h-3.5 w-3.5" aria-hidden />
              </a>
              <a
                href={d.openapi_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-accent-600 hover:underline dark:text-accent-400"
              >
                {t('endpoint.openapi')}
                <ExternalLink className="h-3.5 w-3.5" aria-hidden />
              </a>
            </div>
          </>
        )}
      </div>
    </Card>
  );
}
