/** Result tabs of the customer pack: overview, RFM segments, ABC, cohorts, overdue list. */
import type { ReactNode } from 'react';
import { AlertTriangle, Download, Info } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import type { AbcTable, CustomerAnalysis, CustomerFinding } from '@/api/endpoints';
import { Button } from '@/components/ui/Button';
import { Card } from '@/components/ui/Card';
import { WithHelp } from '@/components/ui/HelpTip';
import { formatDate, formatInteger, formatNumber, formatPercent } from '@/i18n/format';

const money = (v: number) => formatNumber(v, { maximumFractionDigits: 0 });

function Th({ children, right = false }: { children: ReactNode; right?: boolean }) {
  return (
    <th
      scope="col"
      className={`whitespace-nowrap px-2.5 py-1.5 text-[11px] font-medium uppercase tracking-wide text-ink-500 dark:text-ink-400 ${right ? 'text-right' : 'text-left'}`}
    >
      {children}
    </th>
  );
}

const td = 'whitespace-nowrap px-2.5 py-1.5 text-[13px] text-ink-800 dark:text-ink-100';

export function Findings({ findings }: { findings: CustomerFinding[] }) {
  const { t } = useTranslation('data');
  if (findings.length === 0) return null;
  const text = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  return (
    <Card header={t('customers.findingsTitle')}>
      <ul className="space-y-1.5">
        {findings.map((f) => {
          const Icon = f.severity === 'info' ? Info : AlertTriangle;
          const tone =
            f.severity === 'blocker'
              ? 'text-red-600 dark:text-red-400'
              : f.severity === 'warning'
                ? 'text-amber-600 dark:text-amber-400'
                : 'text-ink-500 dark:text-ink-400';
          return (
            <li key={f.code} className="flex items-start gap-2 text-[13px] text-ink-700 dark:text-ink-200">
              <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${tone}`} aria-hidden="true" />
              <span>{text(`customers.findings.${f.code}`, f.params)}</span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

/** Warnings about the value estimate (small data): shown on Segments and after a build. */
export function ValueWarnings({ warnings }: { warnings?: CustomerFinding[] }) {
  const { t } = useTranslation('data');
  if (!warnings?.length) return null;
  const text = t as unknown as (key: string, o?: Record<string, unknown>) => string;
  return (
    <ul className="mb-3 space-y-1.5">
      {warnings.map((w) => (
        <li key={w.code} className="flex items-start gap-2 text-[13px] text-ink-700 dark:text-ink-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" aria-hidden="true" />
          <span>{text(`customers.findings.${w.code}`, w.params)}</span>
        </li>
      ))}
    </ul>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-xl border border-[#ececef] bg-white px-3.5 py-3 dark:border-ink-800 dark:bg-ink-900">
      <div className="text-[12px] text-ink-500 dark:text-ink-400">{label}</div>
      <div className="mt-0.5 text-lg font-semibold tabular-nums text-ink-900 dark:text-ink-50">
        {value}
      </div>
    </div>
  );
}

export function Overview({ data }: { data: CustomerAnalysis }) {
  const { t } = useTranslation('data');
  const k = data.kpis;
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Kpi label={t('customers.kpi.customers')} value={formatInteger(k.customers)} />
        <Kpi label={t('customers.kpi.orders')} value={formatInteger(k.orders)} />
        <Kpi
          label={k.revenue_basis === 'gross' ? t('customers.kpi.revenueGross') : t('customers.kpi.revenue')}
          value={`${money(k.revenue)}${k.currency ? ` ${k.currency}` : ''}`}
        />
        <Kpi label={t('customers.kpi.avgOrder')} value={formatNumber(k.avg_order_value, { maximumFractionDigits: 2 })} />
        <Kpi label={t('customers.kpi.perCustomer')} value={formatNumber(k.orders_per_customer, { maximumFractionDigits: 2 })} />
        <Kpi label={t('customers.kpi.repeat')} value={formatPercent(k.repeat_rate * 100, 0)} />
        <Kpi label={t('customers.kpi.top10')} value={formatPercent(k.top10_share * 100, 0)} />
        <Kpi
          label={t('customers.kpi.period')}
          value={`${formatDate(k.first_date)} - ${formatDate(k.last_date)}`}
        />
      </div>
      <p className="text-[12px] text-ink-500 dark:text-ink-400">
        <WithHelp id="data.customersNetRevenue">
          {k.revenue_basis === 'gross' ? t('customers.kpi.basisGross') : t('customers.kpi.basisNet')}
        </WithHelp>
        {k.guest_orders ? ` ${t('customers.kpi.guests', { count: k.guest_orders })}` : ''}
      </p>
      <Findings findings={data.findings} />
    </div>
  );
}

export function Segments({
  data,
  onDownload,
  control,
}: {
  data: CustomerAnalysis;
  onDownload: () => void;
  control?: ReactNode;
}) {
  const { t } = useTranslation('data');
  const text = t as unknown as (key: string) => string;
  const outlook = new Map((data.value_outlook?.segments ?? []).map((o) => [o.segment, o]));
  const cuts = data.rfm_cuts;
  return (
    <Card
      header={
        <>
          <WithHelp id="data.customersRfm">{t('customers.tabs.segments')}</WithHelp>
          <span className="flex-1" />
          {control}
          <Button variant="secondary" icon={Download} onClick={onDownload}>
            {t('customers.segments.download')}
          </Button>
        </>
      }
    >
      <p className="mb-3 text-[13px] text-ink-600 dark:text-ink-300">{t('customers.segments.intro')}</p>
      {cuts?.frequency_mode === 'bands' ? (
        <p className="mb-3 text-[12px] text-ink-500 dark:text-ink-400">
          {t('customers.segments.bands', {
            share: Math.round(cuts.one_time_share * 100),
            bands: (cuts.frequency_bands ?? []).join(', '),
          })}
        </p>
      ) : null}
      {data.value_outlook ? (
        <p className="mb-3 text-[12px] text-ink-500 dark:text-ink-400">
          <WithHelp id="data.customersValueOutlook">
            {t(
              data.value_outlook.basis === 'margin'
                ? 'customers.segments.outlookMargin'
                : 'customers.segments.outlookRevenue',
              { days: data.value_outlook.days, cutoff: formatDate(data.value_outlook.cutoff) },
            )}
          </WithHelp>
        </p>
      ) : null}
      <ValueWarnings warnings={data.value_warnings} />
      <div className="overflow-x-auto">
        <table className="min-w-full">
          <thead>
            <tr>
              <Th>{t('customers.segments.group')}</Th>
              <Th right>{t('customers.segments.customers')}</Th>
              <Th>{t('customers.segments.revenue')}</Th>
              <Th right>{t('customers.segments.lastOrder')}</Th>
              <Th right>{t('customers.segments.orders')}</Th>
              <Th right>{t('customers.segments.spend')}</Th>
              {data.value_outlook ? (
                <>
                  <Th right>{t('customers.segments.boughtAgain')}</Th>
                  <Th right>{t('customers.segments.avgNext')}</Th>
                </>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {data.segments.map((s) => (
              <tr key={s.segment} className="border-t border-[#f1f1f3] align-top dark:border-ink-800">
                <td className="min-w-[220px] px-2.5 py-1.5 text-[13px]">
                  <div className="font-medium text-ink-900 dark:text-ink-50">
                    {text(`customers.segments.names.${s.segment}.name`)}
                  </div>
                  <div className="text-[12px] text-ink-500 dark:text-ink-400">
                    {text(`customers.segments.names.${s.segment}.todo`)}
                  </div>
                </td>
                <td className={`${td} text-right tabular-nums`}>
                  {formatInteger(s.customers)}{' '}
                  <span className="text-ink-400">({formatPercent(s.share_customers * 100, 0)})</span>
                </td>
                <td className={td}>
                  <div className="flex items-center gap-2">
                    <div className="h-1.5 w-24 rounded-full bg-ink-100 dark:bg-ink-800">
                      <div
                        className="h-1.5 rounded-full bg-accent-600"
                        style={{ width: `${Math.max(2, Math.round(s.share_revenue * 100))}%` }}
                      />
                    </div>
                    <span className="tabular-nums">{formatPercent(s.share_revenue * 100, 0)}</span>
                  </div>
                </td>
                <td className={`${td} text-right tabular-nums`}>{formatNumber(s.avg_recency_days, { maximumFractionDigits: 0 })}</td>
                <td className={`${td} text-right tabular-nums`}>{formatNumber(s.avg_orders, { maximumFractionDigits: 1 })}</td>
                <td className={`${td} text-right tabular-nums`}>{money(s.avg_spend)}</td>
                {data.value_outlook ? (
                  <>
                    <td className={`${td} text-right tabular-nums`}>
                      {outlook.has(s.segment)
                        ? formatPercent((outlook.get(s.segment)?.bought_again ?? 0) * 100, 0)
                        : '-'}
                    </td>
                    <td className={`${td} text-right tabular-nums`}>
                      {outlook.has(s.segment) ? money(outlook.get(s.segment)?.avg_next ?? 0) : '-'}
                    </td>
                  </>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function AbcBlock({ title, table }: { title: string; table: AbcTable }) {
  const { t } = useTranslation('data');
  return (
    <div className="space-y-2">
      <h3 className="text-[13px] font-semibold text-ink-900 dark:text-ink-50">{title}</h3>
      <div className="overflow-x-auto">
        <table className="min-w-full">
          <thead>
            <tr>
              <Th>{t('customers.abc.class')}</Th>
              <Th right>{t('customers.abc.items')}</Th>
              <Th right>{t('customers.abc.revenue')}</Th>
            </tr>
          </thead>
          <tbody>
            {table.classes.map((c) => (
              <tr key={c.class} className="border-t border-[#f1f1f3] dark:border-ink-800">
                <td className={`${td} font-semibold`}>{c.class}</td>
                <td className={`${td} text-right tabular-nums`}>
                  {formatInteger(c.items)} ({formatPercent(c.share_items * 100, 0)})
                </td>
                <td className={`${td} text-right tabular-nums`}>{formatPercent(c.share_revenue * 100, 0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details className="text-[13px]">
        <summary className="cursor-pointer text-ink-600 dark:text-ink-300">{t('customers.abc.top')}</summary>
        <ol className="mt-1.5 space-y-0.5">
          {table.top.map((r) => (
            <li key={r.id} className="flex justify-between gap-3 tabular-nums text-ink-700 dark:text-ink-200">
              <span className="truncate">{r.id}</span>
              <span>
                {money(r.revenue)} <span className="text-ink-400">{r.class}</span>
              </span>
            </li>
          ))}
        </ol>
      </details>
    </div>
  );
}

export function Abc({ data }: { data: CustomerAnalysis }) {
  const { t } = useTranslation('data');
  return (
    <Card header={<WithHelp id="data.customersAbcClass">{t('customers.tabs.abc')}</WithHelp>}>
      <p className="mb-3 text-[13px] text-ink-600 dark:text-ink-300">{t('customers.abc.intro')}</p>
      <div className="grid gap-6 md:grid-cols-2">
        <AbcBlock title={t('customers.abc.customers')} table={data.abc.customers} />
        {data.abc.products ? (
          <AbcBlock title={t('customers.abc.products')} table={data.abc.products} />
        ) : (
          <p className="text-[13px] text-ink-500 dark:text-ink-400">{t('customers.abc.noProducts')}</p>
        )}
      </div>
    </Card>
  );
}

export function Cohorts({ data }: { data: CustomerAnalysis }) {
  const { t } = useTranslation('data');
  const rows = data.cohorts.rows;
  return (
    <Card header={<WithHelp id="data.customersCohort">{t('customers.tabs.cohorts')}</WithHelp>}>
      <p className="mb-3 text-[13px] text-ink-600 dark:text-ink-300">{t('customers.cohorts.intro')}</p>
      {rows.length < 2 ? (
        <p className="text-[13px] text-ink-500">{t('customers.cohorts.empty')}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="min-w-full border-separate border-spacing-0.5">
            <thead>
              <tr>
                <Th>{t('customers.cohorts.cohort')}</Th>
                <Th right>{t('customers.cohorts.size')}</Th>
                {data.cohorts.months.map((m) => (
                  <Th key={m} right>
                    {m}
                  </Th>
                ))}
                <Th right>{t('customers.cohorts.perCustomer')}</Th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.cohort}>
                  <td className={td}>{r.cohort}</td>
                  <td className={`${td} text-right tabular-nums`}>{formatInteger(r.customers)}</td>
                  {r.retention.map((v, i) => (
                    <td
                      key={i}
                      title={v === null ? undefined : formatPercent(v * 100, 0)}
                      className="h-7 min-w-[34px] rounded text-center text-[11px] tabular-nums text-ink-900 dark:text-ink-50"
                      style={
                        v === null
                          ? undefined
                          : { background: `rgba(37, 99, 235, ${Math.min(0.85, 0.08 + v * 0.9).toFixed(2)})` }
                      }
                    >
                      {v === null ? '' : Math.round(v * 100)}
                    </td>
                  ))}
                  <td className={`${td} text-right tabular-nums`}>{money(r.revenue_per_customer)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export function Watch({
  data,
  onDownload,
  control,
}: {
  data: CustomerAnalysis;
  onDownload: () => void;
  control?: ReactNode;
}) {
  const { t } = useTranslation('data');
  return (
    <Card
      header={
        <>
          <WithHelp id="data.customersOverdue">{t('customers.tabs.watch')}</WithHelp>
          <span className="flex-1" />
          {data.watch_total > 0 ? control : null}
          {data.watch_total > 0 ? (
            <Button variant="secondary" icon={Download} onClick={onDownload}>
              {t('customers.watch.download')}
            </Button>
          ) : null}
        </>
      }
    >
      <p className="mb-3 text-[13px] text-ink-600 dark:text-ink-300">{t('customers.watch.intro')}</p>
      <p className="mb-3 text-[12px] text-ink-500 dark:text-ink-400">{t('customers.watch.respond')}</p>
      {data.watch_total === 0 ? (
        <p className="text-[13px] text-ink-500">{t('customers.watch.empty')}</p>
      ) : (
        <>
          <p className="mb-2 text-[13px] font-medium text-ink-800 dark:text-ink-100">
            {t('customers.watch.total', { count: data.watch_total })}
          </p>
          <div className="overflow-x-auto">
            <table className="min-w-full">
              <thead>
                <tr>
                  <Th>{t('customers.watch.customer')}</Th>
                  <Th right>{t('customers.watch.orders')}</Th>
                  <Th right>{t('customers.watch.spent')}</Th>
                  <Th right>{t('customers.watch.since')}</Th>
                  <Th right>{t('customers.watch.usual')}</Th>
                </tr>
              </thead>
              <tbody>
                {data.watch_list.map((w) => (
                  <tr key={w.customer} className="border-t border-[#f1f1f3] dark:border-ink-800">
                    <td className={`${td} max-w-[220px] truncate`}>{w.customer}</td>
                    <td className={`${td} text-right tabular-nums`}>{w.orders}</td>
                    <td className={`${td} text-right tabular-nums`}>{money(w.spent)}</td>
                    <td className={`${td} text-right tabular-nums`}>{w.days_since_last}</td>
                    <td className={`${td} text-right tabular-nums`}>{formatNumber(w.usual_gap_days, { maximumFractionDigits: 0 })}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Card>
  );
}

