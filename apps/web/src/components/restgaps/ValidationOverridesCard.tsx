/** Settings > model validation: the emergency overrides used so far (audit evidence). */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { errorMessage } from '@/api/client';
import { restGapsApi } from '@/api/restGaps';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';

export function ValidationOverridesCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('restgaps');
  const list = useQuery({
    queryKey: ['validation', 'overrides', wsId],
    queryFn: () => restGapsApi.validationOverrides(wsId),
    retry: false,
  });
  const rows = list.data ?? [];
  return (
    <section aria-labelledby="validation-overrides-title" className="space-y-2">
      <h3 id="validation-overrides-title" className="flex items-center gap-1.5 text-sm font-semibold text-ink-900 dark:text-ink-50">
        {t('overrides.title')}
        <HelpTip id="platform.validationOverrides" />
      </h3>
      <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('overrides.lead')}</p>
      {list.isPending ? <p className="hint">{t('overrides.loading')}</p> : null}
      {list.error ? (
        <p role="alert" className="error">
          {errorMessage(list.error)}
        </p>
      ) : null}
      {list.data && rows.length === 0 ? <p className="hint">{t('overrides.none')}</p> : null}
      {rows.length > 0 ? (
        <div className="overflow-x-auto rounded-xl border border-ink-200 dark:border-ink-800">
          <table className="w-full text-left text-[13px]">
            <thead className="text-xs text-ink-500 dark:text-ink-400">
              <tr>
                <th className="px-3 py-2">{t('overrides.at')}</th>
                <th className="px-3 py-2">{t('overrides.model')}</th>
                <th className="px-3 py-2">{t('overrides.action')}</th>
                <th className="px-3 py-2">{t('overrides.reason')}</th>
                <th className="px-3 py-2">{t('overrides.by')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((o) => (
                <tr key={o.id} className="border-t border-ink-200 dark:border-ink-800">
                  <td className="px-3 py-2">{o.at ? formatDateTime(o.at) : '-'}</td>
                  <td className="px-3 py-2">{o.model ?? o.slug ?? '-'}</td>
                  <td className="px-3 py-2">{o.action ?? '-'}</td>
                  <td className="px-3 py-2">{o.reason ?? '-'}</td>
                  <td className="px-3 py-2">{o.by?.name ?? '-'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
