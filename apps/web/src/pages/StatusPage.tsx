/** /status: the public service status page (no sign-in): state now + 90 days per component. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { CircleAlert, CircleCheck, CircleHelp } from 'lucide-react';
import { statusApi } from '@/api/endpoints';
import { APP_NAME } from '@/config';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';

type State = 'operational' | 'degraded' | 'unknown';

const STATE_ICON = { operational: CircleCheck, degraded: CircleAlert, unknown: CircleHelp } as const;
const STATE_TEXT: Record<State, string> = {
  operational: 'text-success-700 dark:text-success-500',
  degraded: 'text-warn-700 dark:text-warn-500',
  unknown: 'text-ink-500',
};

function barClass(uptime: number | null): string {
  if (uptime == null) return 'bg-ink-200 dark:bg-ink-700';
  if (uptime >= 99.9) return 'bg-success-600';
  if (uptime >= 95) return 'bg-warn-500';
  return 'bg-danger-600';
}

export function StatusPage() {
  const { t } = useTranslation('deploy');
  const q = useQuery({
    queryKey: ['public-status'],
    queryFn: statusApi.get,
    refetchInterval: 60_000,
    retry: 1,
  });
  const doc = q.data;
  const Icon = doc ? STATE_ICON[doc.state] : CircleHelp;
  return (
    <div className="min-h-screen bg-[#f7f7f8] dark:bg-ink-950">
      <header className="border-b border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
        <div className="mx-auto flex max-w-[720px] items-center justify-between px-4 py-3">
          <Link to="/" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
            {APP_NAME}
          </Link>
          <a href="/api/v1/public/status/feed.xml" className="text-sm text-accent-600 hover:underline">
            {t('statusPage.feed')}
          </a>
        </div>
      </header>
      <main className="mx-auto max-w-[720px] space-y-5 px-4 py-8">
        <h1 className="text-2xl font-semibold tracking-tight text-ink-900 dark:text-ink-50">
          {t('statusPage.title')}
        </h1>
        {q.isError ? (
          <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
            {t('statusPage.loadError')}
          </p>
        ) : !doc ? (
          <p className="text-sm text-ink-500">…</p>
        ) : (
          <>
            <div className="rounded-xl border border-[#ececef] bg-white px-4 py-3 dark:border-ink-800 dark:bg-ink-900">
              <p className={`flex items-center gap-2 text-[15px] font-semibold ${STATE_TEXT[doc.state]}`}>
                <Icon className="h-5 w-5" aria-hidden />
                {t(`statusPage.state.${doc.state}`)}
              </p>
              <p className="mt-0.5 text-[12px] text-ink-500">
                {t('statusPage.updated', { date: formatDateTime(doc.updated_at) })}
              </p>
            </div>
            <ul className="space-y-3">
              {doc.components.map((c) => {
                const CIcon = STATE_ICON[c.state];
                return (
                  <li
                    key={c.id}
                    className="rounded-xl border border-[#ececef] bg-white px-4 py-3 dark:border-ink-800 dark:bg-ink-900"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-[14px] font-medium text-ink-900 dark:text-ink-50">
                        {t(`statusPage.component.${c.id}`)}
                      </span>
                      <span className={`inline-flex items-center gap-1 text-[12.5px] ${STATE_TEXT[c.state]}`}>
                        <CIcon className="h-3.5 w-3.5" aria-hidden />
                        {t(`statusPage.componentState.${c.state}`)}
                      </span>
                      <span className="ml-auto inline-flex items-center gap-1 text-[12.5px] text-ink-500">
                        {c.uptime_90d == null
                          ? t('statusPage.noData')
                          : t('statusPage.uptime', { value: c.uptime_90d })}
                        <HelpTip id="deploy.uptime" />
                      </span>
                    </div>
                    <div className="mt-2 flex h-6 gap-px" role="img" aria-label={t('statusPage.uptime', { value: c.uptime_90d ?? 0 })}>
                      {c.days.map((d) => (
                        <span
                          key={d.day}
                          title={t('statusPage.dayTitle', {
                            day: d.day,
                            value: d.uptime == null ? t('statusPage.noData') : `${d.uptime}%`,
                          })}
                          className={`min-w-0 flex-1 rounded-[1px] ${barClass(d.uptime)}`}
                        />
                      ))}
                    </div>
                  </li>
                );
              })}
            </ul>
            <section className="space-y-1">
              <h2 className="text-[13.5px] font-semibold text-ink-900 dark:text-ink-50">
                {t('statusPage.policyTitle')}
              </h2>
              <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('statusPage.policyBody')}</p>
            </section>
          </>
        )}
      </main>
    </div>
  );
}
