/**
 * Container images agents built, pulled or found locally for one environment
 * version, newest first. Loaded only when shown. The digest is what makes a
 * run reproducible: the same digest is the same software.
 */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { trainingEnvironmentsApi } from '@/api/training';
import { CopyField } from '@/components/deploy/CopyField';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatBytes } from '@/i18n/format';

export function EnvironmentBuilds({ environmentId }: { environmentId: string }) {
  const { t } = useTranslation('training');
  const q = useQuery({
    queryKey: ['training-environment-builds', environmentId],
    queryFn: () => trainingEnvironmentsApi.builds(environmentId),
  });
  return (
    <section className="mt-2 space-y-2" aria-label={t('env.builds.title')} data-testid="environment-builds">
      <h4 className="text-xs font-semibold uppercase tracking-wide text-ink-500">
        <WithHelp id="training.imageDigest">{t('env.builds.title')}</WithHelp>
      </h4>
      {q.isLoading && <p className="hint">{t('env.builds.loading')}</p>}
      {q.error && <p className="error">{errorMessage(q.error)}</p>}
      {q.data && q.data.length === 0 && <p className="hint">{t('env.builds.empty')}</p>}
      <ul className="space-y-3">
        {(q.data ?? []).map((b) => (
          <li key={b.id} className="rounded-lg border border-ink-100 p-2.5 dark:border-ink-800">
            <CopyField label={t('env.builds.digest')} value={b.image_digest} />
            <dl className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-600 dark:text-ink-300">
              <div>
                <dt className="inline text-ink-500">{t('env.builds.ref')}: </dt>
                <dd className="inline font-mono" data-i18n-ignore>
                  {b.image_ref}
                </dd>
              </div>
              <div>
                <dt className="inline text-ink-500">{t('env.builds.source')}: </dt>
                <dd className="inline">{t(`env.builds.sources.${b.source}`)}</dd>
              </div>
              {b.registry_ref ? (
                <div>
                  <dt className="inline text-ink-500">{t('env.builds.registry')}: </dt>
                  <dd className="inline font-mono" data-i18n-ignore>
                    {b.registry_ref}
                  </dd>
                </div>
              ) : null}
              {b.base_image ? (
                <div>
                  <dt className="inline text-ink-500">{t('env.builds.base')}: </dt>
                  <dd className="inline font-mono" data-i18n-ignore>
                    {b.base_image}
                  </dd>
                </div>
              ) : null}
              {b.size_bytes != null ? (
                <div>
                  <dt className="inline text-ink-500">{t('env.builds.size')}: </dt>
                  <dd className="inline">{formatBytes(b.size_bytes)}</dd>
                </div>
              ) : null}
              {b.build_seconds != null ? <div>{t('env.builds.seconds', { count: Math.round(b.build_seconds) })}</div> : null}
              <div>{t('env.builds.uses', { count: b.use_count })}</div>
            </dl>
          </li>
        ))}
      </ul>
    </section>
  );
}
