/** Security page: whether row security filters my view, my attributes and which data sources filter me. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Filter } from 'lucide-react';
import { errorMessage } from '@/api/client';
import { dataSourcesApi } from '@/api/endpoints';
import { restGapsApi } from '@/api/restGaps';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';

export function MyRowSecurityCard({ wsId }: { wsId: string }) {
  const { t } = useTranslation('restgaps');
  const me = useQuery({ queryKey: ['rls', 'me', wsId], queryFn: () => restGapsApi.myRowSecurity(wsId), retry: false });
  const sources = useQuery({
    queryKey: ['rls', 'me', 'sources', wsId],
    queryFn: () => dataSourcesApi.list(wsId),
    enabled: !!me.data?.enforced && me.data.protected_targets.length > 0,
    retry: false,
  });
  const names = new Map((sources.data ?? []).map((s) => [s.id, s.name]));
  const d = me.data;
  const attrs = Object.entries(d?.attributes ?? {});
  return (
    <Card
      header={
        <>
          <Filter className="h-4 w-4 text-ink-500" aria-hidden />
          <WithHelp id="platform.myRowSecurity">{t('rls.title')}</WithHelp>
        </>
      }
    >
      <div className="space-y-2 text-sm text-ink-700 dark:text-ink-200">
        <p>{t('rls.lead')}</p>
        {me.error ? (
          <p role="alert" className="text-red-600 dark:text-red-400">
            {errorMessage(me.error)}
          </p>
        ) : null}
        {d ? (
          <div data-testid="my-row-security" className="space-y-2">
            <p className="font-medium">{d.enforced ? t('rls.filtered') : t('rls.notFiltered')}</p>
            <p>
              <span className="text-ink-500 dark:text-ink-400">{t('rls.role')}: </span>
              {d.role}
            </p>
            {d.enforced ? (
              <>
                <div>
                  <p className="text-ink-500 dark:text-ink-400">{t('rls.attributes')}</p>
                  {attrs.length === 0 ? (
                    <p>{t('rls.noAttributes')}</p>
                  ) : (
                    <ul className="list-disc pl-5">
                      {attrs.map(([k, v]) => (
                        <li key={k}>
                          <span className="font-mono text-[12.5px]">{k}</span>: {v.join(', ')}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
                {d.protected_targets.length > 0 ? (
                  <div>
                    <p className="text-ink-500 dark:text-ink-400">{t('rls.sources')}</p>
                    <ul className="list-disc pl-5">
                      {d.protected_targets.map((id) => (
                        <li key={id}>{names.get(id) ?? t('rls.unknownSource')}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </>
            ) : null}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
