/** /status: the public service status page (no sign-in): state now + 90 days per component. */
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { Link } from 'react-router-dom';
import { CircleAlert, CircleCheck, CircleHelp, CircleX } from 'lucide-react';
import { statusApi } from '@/api/endpoints';
import type { StatusIncident, StatusState } from '@/api/types';
import { APP_NAME } from '@/config';
import { HelpTip } from '@/components/ui/HelpTip';
import { formatDateTime } from '@/i18n/format';

type State = StatusState;

const STATE_ICON = {
  operational: CircleCheck,
  degraded: CircleAlert,
  down: CircleX,
  unknown: CircleHelp,
} as const;
const STATE_TEXT: Record<State, string> = {
  operational: 'text-success-700 dark:text-success-500',
  degraded: 'text-warn-700 dark:text-warn-500',
  down: 'text-danger-700 dark:text-danger-400',
  unknown: 'text-ink-500',
};

function barClass(day: { uptime: number | null; state: 'up' | 'degraded' | 'down' | null }): string {
  if (day.uptime == null) return 'bg-ink-200 dark:bg-ink-700';
  if (day.state === 'down') return day.uptime >= 95 ? 'bg-warn-500' : 'bg-danger-600';
  if (day.state === 'degraded') return 'bg-warn-500';
  return 'bg-success-600';
}

function Incident({ inc, lang }: { inc: StatusIncident; lang: 'en' | 'es' }) {
  const { t } = useTranslation('deploy');
  return (
    <li className="rounded-xl border border-[#ececef] bg-white px-4 py-3 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[14px] font-medium text-ink-900 dark:text-ink-50">{inc.title[lang]}</span>
        <span className="text-[12px] text-ink-500">{t(`statusPage.impact.${inc.impact}`)}</span>
        <span
          className={`ml-auto text-[12.5px] ${inc.status === 'resolved' ? STATE_TEXT.operational : STATE_TEXT.degraded}`}
        >
          {t(`statusPage.incidentStatus.${inc.status}`)}
        </span>
      </div>
      <ul className="mt-2 space-y-1.5">
        {[...inc.updates].reverse().map((u) => (
          <li key={u.at + u.status} className="text-[13px] text-ink-700 dark:text-ink-200">
            <span className="text-[12px] text-ink-500">
              {formatDateTime(u.at)} · {t(`statusPage.incidentStatus.${u.status}`)}
            </span>
            <br />
            {u.message[lang]}
          </li>
        ))}
      </ul>
    </li>
  );
}

export function StatusPage() {
  const { t, i18n } = useTranslation('deploy');
  const lang = i18n.language?.startsWith('es') ? 'es' : 'en';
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
          <span className="flex items-center gap-4">
            <a href="/api/v1/public/status" className="text-sm text-accent-600 hover:underline">
              {t('statusPage.json')}
            </a>
            <a
              href={`/api/v1/public/status/feed.xml?lang=${lang}`}
              className="text-sm text-accent-600 hover:underline"
            >
              {t('statusPage.feed')}
            </a>
          </span>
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
                      {c.latency_ms != null && (
                        <span className="text-[12px] text-ink-500">
                          {t('statusPage.latency', { ms: c.latency_ms })}
                        </span>
                      )}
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
                          className={`min-w-0 flex-1 rounded-[1px] ${barClass(d)}`}
                        />
                      ))}
                    </div>
                  </li>
                );
              })}
            </ul>
            <section className="space-y-2">
              <h2 className="text-[13.5px] font-semibold text-ink-900 dark:text-ink-50">
                {t('statusPage.incidentsTitle')}
              </h2>
              {doc.incidents.length === 0 ? (
                <p className="text-[13px] text-ink-600 dark:text-ink-300">{t('statusPage.noIncidents')}</p>
              ) : (
                <ul className="space-y-3">
                  {doc.incidents.map((inc) => (
                    <Incident key={inc.id} inc={inc} lang={lang} />
                  ))}
                </ul>
              )}
            </section>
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
