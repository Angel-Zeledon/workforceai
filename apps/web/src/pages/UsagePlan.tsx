/**
 * /workspaces/:wsId/billing — the workspace's plan, its limits and real
 * usage counts from the API. When the server has no payment provider the
 * plan is "Self-hosted — no limits" and no upgrade actions are shown. Only
 * workspace owners / admins (server-decided `can_manage`) see Upgrade,
 * Manage billing, the ONVO cancel switch and the payments list.
 *
 * Providers: Stripe redirects to its hosted Checkout; ONVO Pay opens its
 * own payment frame in a dialog (`OnvoPayDialog`). Either way the plan
 * changes only when the server has read the paid subscription back.
 */

import { useState, type ComponentType } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import {
  Activity,
  Check,
  CircleCheck,
  Cpu,
  CreditCard,
  Database,
  ExternalLink,
  FileUp,
  Receipt,
  HardDrive,
  Infinity as InfinityIcon,
  Info,
  Server,
  Users,
} from 'lucide-react';
import { billingApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import { SALES_EMAIL } from '@/config';
import type {
  BillingOverview,
  BillingPayment,
  OnvoCheckout,
  PaymentProvider,
  PlanLimits,
  PlanOption,
  UsageItem,
} from '@/api/types';
import { OnvoPayDialog } from '@/components/billing/OnvoPayDialog';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { formatBytes } from '@/pages/usagePlan.helpers';
import { formatDate, formatInteger, formatNumber } from '@/i18n/format';
import { HelpTip, WithHelp, type HelpId } from '@/components/ui/HelpTip';

type PaidPlan = 'pro' | 'team';

function formatAmount(p: BillingPayment): string | null {
  if (p.amount_minor === null || !p.currency) return null;
  try {
    return formatNumber(p.amount_minor / 100, { style: 'currency', currency: p.currency });
  } catch {
    // Unknown currency code: show the number and the code as reported.
    return `${formatNumber(p.amount_minor / 100, { minimumFractionDigits: 2 })} ${p.currency}`;
  }
}

/** Localised plan name; an id this build does not know keeps the server's label. */
function planName(t: TFunction<'settings'>, id: string, fallback: string): string {
  return t(`usagePlan.plans.${id}` as 'usagePlan.plans.free', { defaultValue: fallback });
}

function formatValue(value: number, unit: UsageItem['unit']): string {
  return unit === 'bytes' ? formatBytes(value) : formatInteger(value);
}

/** Translated meter label per usage key; the API label is the fallback. */
const USAGE_LABEL_KEYS = {
  datasets: 'usagePlan.usageLabels.datasets',
  storage: 'usagePlan.usageLabels.storage',
  concurrent_trials: 'usagePlan.usageLabels.concurrentTrials',
  members: 'usagePlan.usageLabels.members',
} as const satisfies Record<UsageItem['key'], string>;

const USAGE_ICONS: Record<UsageItem['key'], ComponentType<{ className?: string }>> = {
  datasets: Database,
  storage: HardDrive,
  concurrent_trials: Activity,
  members: Users,
};

const QUOTA_HELP = {
  datasets: 'workspace.quotaDatasets',
  storage: 'workspace.quotaStorage',
  concurrent_trials: 'workspace.quotaTrials',
  members: 'workspace.quotaMembers',
} as const satisfies Record<UsageItem['key'], HelpId>;

function meterTone(ratio: number): string {
  if (ratio >= 1) return 'bg-red-500';
  if (ratio >= 0.8) return 'bg-amber-500';
  return 'bg-accent-600';
}

function UsageMeter({ item }: { item: UsageItem }) {
  const { t } = useTranslation('settings');
  const Icon = USAGE_ICONS[item.key];
  const labelKey = USAGE_LABEL_KEYS[item.key] as (typeof USAGE_LABEL_KEYS)[UsageItem['key']] | undefined;
  const label = labelKey ? t(labelKey) : item.label;
  const limited = item.max !== null;
  const ratio = limited ? (item.max === 0 ? 1 : item.current / (item.max as number)) : 0;
  const pct = Math.min(100, Math.round(ratio * 100));
  // Colour is not the only near-limit cue: a text badge and aria-valuetext.
  const level = !limited ? 'ok' : ratio >= 1 ? 'at' : ratio >= 0.8 ? 'near' : 'ok';
  const valueParams = limited
    ? { current: formatValue(item.current, item.unit), max: formatValue(item.max as number, item.unit) }
    : null;
  return (
    <div className="rounded-xl border border-[#ececef] bg-white p-3.5 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2 text-sm font-medium text-ink-800 dark:text-ink-100">
          <Icon className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
          <span className="truncate">{label}</span>
          <HelpTip id={QUOTA_HELP[item.key]} />
          {level === 'near' && <span className="pill-warn shrink-0">{t('usagePlan.nearLimit')}</span>}
          {level === 'at' && <span className="pill-danger shrink-0">{t('usagePlan.atLimit')}</span>}
        </div>
        <div className="shrink-0 text-sm tabular-nums text-ink-600 dark:text-ink-300">
          <span className="font-semibold text-ink-900 dark:text-ink-50">
            {formatValue(item.current, item.unit)}
          </span>
          {limited ? (
            <span> / {formatValue(item.max as number, item.unit)}</span>
          ) : (
            <span className="inline-flex items-center gap-1 pl-1 text-ink-500">
              <InfinityIcon className="h-3.5 w-3.5" aria-hidden />
              <span className="sr-only">{t('usagePlan.unlimited')}</span>
            </span>
          )}
        </div>
      </div>
      {limited ? (
        <div
          role="meter"
          aria-label={t('usagePlan.meterAria', { label })}
          aria-valuemin={0}
          aria-valuemax={item.max as number}
          aria-valuenow={item.current}
          aria-valuetext={
            valueParams
              ? level === 'at'
                ? t('usagePlan.meterValueAt', valueParams)
                : level === 'near'
                  ? t('usagePlan.meterValueNear', valueParams)
                  : t('usagePlan.meterValue', valueParams)
              : undefined
          }
          className="mt-3 h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
        >
          <div className={`h-full rounded-full ${meterTone(ratio)}`} style={{ width: `${pct}%` }} />
        </div>
      ) : (
        <p className="mt-2 text-xs text-ink-500">{t('usagePlan.noLimit')}</p>
      )}
    </div>
  );
}

function limitLines(l: PlanLimits, t: TFunction<'settings'>): string[] {
  const n = (v: number | null) => formatInteger(v);
  const b = (v: number | null) => (v === null ? '' : formatBytes(v));
  return [
    l.max_datasets === null
      ? t('usagePlan.limits.datasetsUnlimited')
      : t('usagePlan.limits.datasets', { value: n(l.max_datasets) }),
    l.max_dataset_bytes === null
      ? t('usagePlan.limits.perDatasetUnlimited')
      : t('usagePlan.limits.perDataset', { value: b(l.max_dataset_bytes) }),
    l.max_storage_bytes === null
      ? t('usagePlan.limits.storageUnlimited')
      : t('usagePlan.limits.storage', { value: b(l.max_storage_bytes) }),
    l.max_concurrent_trials === null
      ? t('usagePlan.limits.concurrentTrialsUnlimited')
      : t('usagePlan.limits.concurrentTrials', { value: n(l.max_concurrent_trials) }),
    l.max_members === null
      ? t('usagePlan.limits.membersUnlimited')
      : t('usagePlan.limits.members', { value: n(l.max_members) }),
    l.gpu ? t('usagePlan.limits.gpu') : t('usagePlan.limits.cpuOnly'),
    ...(l.max_runs_per_day ? [t('usagePlan.limits.runsPerDay', { value: n(l.max_runs_per_day) })] : []),
    ...(l.max_trial_seconds
      ? [t('usagePlan.limits.trialMinutes', { value: n(Math.round(l.max_trial_seconds / 60)) })]
      : []),
    ...(l.max_forecast_series
      ? [t('usagePlan.limits.forecastSeries', { value: n(l.max_forecast_series) })]
      : []),
  ];
}

function PlanCard({
  plan,
  data,
  onUpgrade,
  pending,
}: {
  plan: PlanOption;
  data: BillingOverview;
  onUpgrade: (id: PaidPlan, provider: PaymentProvider) => void;
  pending: boolean;
}) {
  const { t } = useTranslation('settings');
  const canBuy =
    data.can_manage && plan.purchasable && !plan.is_current && !data.has_subscription && plan.id !== 'free';
  const providers = plan.providers ?? [];
  const soon = data.payments_open === false && !plan.is_current && plan.id !== 'free';
  return (
    <section
      className={`flex flex-col rounded-xl border bg-white p-4 dark:bg-ink-900 ${
        plan.is_current
          ? 'border-accent-500 ring-1 ring-accent-500/30'
          : 'border-[#ececef] dark:border-ink-800'
      }`}
      aria-label={t('usagePlan.planAria', { plan: planName(t, plan.id, plan.label) })}
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{planName(t, plan.id, plan.label)}</h3>
        {plan.is_current ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-accent-50 px-2 py-0.5 text-xs font-medium text-accent-700 dark:bg-accent-950 dark:text-accent-300">
            <CircleCheck className="h-3.5 w-3.5" aria-hidden />
            {t('usagePlan.currentPlan')}
          </span>
        ) : null}
      </div>
      {plan.price_label ? (
        <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">{plan.price_label}</p>
      ) : null}
      <ul className="mt-3 flex-1 space-y-1.5 text-[13px] text-ink-700 dark:text-ink-300">
        {limitLines(plan.limits, t).map((line) => (
          <li key={line} className="flex items-start gap-2">
            <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-600" aria-hidden />
            <span>{line}</span>
          </li>
        ))}
      </ul>
      {soon ? (
        <div className="mt-4 flex flex-col gap-2">
          <p className="text-xs font-medium text-ink-600 dark:text-ink-300">{t('usagePlan.paymentsSoon')}</p>
          <a className="btn-secondary w-full" href={`mailto:${data.sales_email || SALES_EMAIL}`}>
            {t('usagePlan.contactSales')}
          </a>
        </div>
      ) : null}
      {canBuy && providers.length === 1 ? (
        <Button
          variant="primary"
          className="mt-4 w-full"
          disabled={pending}
          onClick={() => onUpgrade(plan.id as PaidPlan, providers[0])}
        >
          {t('usagePlan.upgradeTo', { plan: planName(t, plan.id, plan.label) })}
        </Button>
      ) : null}
      {canBuy && providers.length > 1 ? (
        <div className="mt-4 flex flex-col gap-2">
          {providers.map((provider, i) => (
            <Button
              key={provider}
              variant={i === 0 ? 'primary' : 'secondary'}
              className="w-full"
              disabled={pending}
              aria-label={`${t('usagePlan.upgradeTo', { plan: plan.label })}: ${t(`usagePlan.payWith.${provider}`)}`}
              onClick={() => onUpgrade(plan.id as PaidPlan, provider)}
            >
              {t(`usagePlan.payWith.${provider}`)}
            </Button>
          ))}
        </div>
      ) : null}
    </section>
  );
}

function PaymentsList({ wsId }: { wsId: string }) {
  const { t } = useTranslation('settings');
  const payments = useQuery({
    queryKey: ['billing-payments', wsId],
    queryFn: () => billingApi.payments(wsId),
    enabled: !!wsId,
  });
  const rows = payments.data ?? [];
  return (
    <section aria-labelledby="payments-heading" className="space-y-3">
      <h2
        id="payments-heading"
        className="flex items-center gap-2 text-sm font-semibold text-ink-900 dark:text-ink-50"
      >
        <Receipt className="h-4 w-4 text-ink-500" aria-hidden />
        {t('usagePlan.payments.heading')}
      </h2>
      {payments.error ? (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(payments.error)}
        </p>
      ) : null}
      {payments.isSuccess && rows.length === 0 ? (
        <p className="text-sm text-ink-500 dark:text-ink-400">{t('usagePlan.payments.empty')}</p>
      ) : null}
      {rows.length > 0 ? (
        <div className="overflow-x-auto rounded-xl border border-[#ececef] bg-white dark:border-ink-800 dark:bg-ink-900">
          <table className="w-full min-w-[520px] text-left text-[13px]">
            <thead className="text-xs text-ink-500 dark:text-ink-400">
              <tr className="border-b border-[#ececef] dark:border-ink-800">
                <th scope="col" className="px-3.5 py-2 font-medium">{t('usagePlan.payments.date')}</th>
                <th scope="col" className="px-3.5 py-2 font-medium">{t('usagePlan.payments.plan')}</th>
                <th scope="col" className="px-3.5 py-2 text-right font-medium">
                  {t('usagePlan.payments.amount')}
                </th>
                <th scope="col" className="px-3.5 py-2 font-medium">{t('usagePlan.payments.provider')}</th>
                <th scope="col" className="px-3.5 py-2 font-medium"><WithHelp id="workspace.paidThrough">{t('usagePlan.payments.paidThrough')}</WithHelp></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.id} className="border-b border-[#ececef] last:border-0 dark:border-ink-800">
                  <td className="px-3.5 py-2 tabular-nums text-ink-800 dark:text-ink-100">
                    {formatDate(p.paid_at, 'date')}
                  </td>
                  <td className="px-3.5 py-2 text-ink-800 dark:text-ink-100">
                    {p.plan_label}
                    {p.status === 'paid' ? (
                      <span className="pill-success ml-2">{t('usagePlan.payments.status.paid')}</span>
                    ) : null}
                  </td>
                  <td className="px-3.5 py-2 text-right tabular-nums text-ink-900 dark:text-ink-50">
                    {formatAmount(p) ?? (
                      <span className="text-ink-500">{t('usagePlan.payments.amountUnknown')}</span>
                    )}
                  </td>
                  <td className="px-3.5 py-2 text-ink-600 dark:text-ink-300">
                    {p.provider === 'onvo' || p.provider === 'stripe'
                      ? t(`usagePlan.providerNames.${p.provider}`)
                      : p.provider}
                  </td>
                  <td className="px-3.5 py-2 tabular-nums text-ink-600 dark:text-ink-300">
                    {p.period_end ? formatDate(p.period_end, 'date') : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

export function UsagePlan() {
  const { t } = useTranslation('settings');
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [params] = useSearchParams();
  const checkout = params.get('checkout');

  const billing = useQuery({
    queryKey: ['billing', wsId],
    queryFn: () => billingApi.get(wsId),
    enabled: !!wsId,
  });

  const queryClient = useQueryClient();
  const [onvoCheckout, setOnvoCheckout] = useState<OnvoCheckout | null>(null);
  const [notice, setNotice] = useState<{ kind: 'activated' | 'pending'; plan: string } | null>(null);

  const upgrade = useMutation({
    mutationFn: async ({ plan, provider }: { plan: PaidPlan; provider: PaymentProvider }) => {
      if (provider === 'onvo') {
        setOnvoCheckout(await billingApi.onvoCheckout(wsId, plan));
        return;
      }
      const { url } = await billingApi.checkout(wsId, plan);
      window.location.assign(url);
    },
  });
  const onvoCancel = useMutation({
    mutationFn: (cancel: boolean) => billingApi.onvoCancel(wsId, cancel),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['billing', wsId] }),
  });
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['billing', wsId] });
    void queryClient.invalidateQueries({ queryKey: ['billing-payments', wsId] });
  };
  const portal = useMutation({
    mutationFn: () => billingApi.portal(wsId),
    onSuccess: ({ url }) => window.location.assign(url),
  });

  const data = billing.data;
  const selfHosted = data?.plan === 'self_hosted';
  const subProvider = data?.subscription_provider ?? null;
  const planLabel = (id: string) => data?.plans.find((p) => p.id === id)?.label ?? id;

  return (
    <div className="space-y-6">
      <SectionHeader
        help={<HelpTip id="workspace.plan" />}
        title={t('usagePlan.title')}
        description={selfHosted ? t('usagePlan.subtitleSelfHosted') : t('usagePlan.subtitle')}
        action={
          data?.can_manage && data.has_subscription && subProvider === 'stripe' ? (
            <Button icon={ExternalLink} onClick={() => portal.mutate()} disabled={portal.isPending}>
              {t('usagePlan.manageBilling')}
            </Button>
          ) : null
        }
      />

      {checkout === 'success' && data && !selfHosted ? (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-xl border border-accent-200 bg-accent-50 px-3.5 py-3 text-sm text-accent-900 dark:border-accent-900 dark:bg-accent-950/50 dark:text-accent-100"
        >
          <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          <span>{t('usagePlan.checkoutComplete')}</span>
        </div>
      ) : null}

      {notice ? (
        <div
          role="status"
          className="flex items-start gap-2.5 rounded-xl border border-accent-200 bg-accent-50 px-3.5 py-3 text-sm text-accent-900 dark:border-accent-900 dark:bg-accent-950/50 dark:text-accent-100"
        >
          {notice.kind === 'activated' ? (
            <CircleCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          ) : (
            <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          )}
          <span>
            {notice.kind === 'activated'
              ? t('usagePlan.paymentActivated', { plan: planLabel(notice.plan) })
              : t('usagePlan.paymentPending')}
          </span>
        </div>
      ) : null}

      {billing.isLoading ? <p className="text-sm text-ink-500">{t('states.loading', { ns: 'common' })}</p> : null}
      {billing.error ? (
        <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
          {errorMessage(billing.error)}
        </p>
      ) : null}

      {data ? (
        <>
          <Card
            header={
              <>
                {selfHosted ? (
                  <Server className="h-4 w-4 text-ink-500" aria-hidden />
                ) : (
                  <CreditCard className="h-4 w-4 text-ink-500" aria-hidden />
                )}
                <span>{t('usagePlan.currentPlan')}</span>
              </>
            }
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-lg font-semibold text-ink-900 dark:text-ink-50">
                  {selfHosted ? t('usagePlan.selfHostedPlan') : planName(t, data.plan, data.plan_label)}
                </p>
                <p className="mt-0.5 text-sm text-ink-500 dark:text-ink-400">
                  {selfHosted
                    ? t('usagePlan.selfHostedBody')
                    : data.plan_status
                      ? t('usagePlan.subscriptionStatus', {
                            status: t(`usagePlan.status.${data.plan_status}` as 'usagePlan.status.active', {
                              defaultValue: data.plan_status,
                            }),
                          })
                      : data.plan === 'free'
                        ? t('usagePlan.noSubscription')
                        : null}
                </p>
                {subProvider ? (
                  <p className="mt-0.5 text-sm text-ink-500 dark:text-ink-400">
                    {t('usagePlan.billedThrough', { provider: t(`usagePlan.providerNames.${subProvider}`) })}
                  </p>
                ) : null}
                {subProvider === 'onvo' && data.period_end ? (
                  <p className="mt-0.5 text-sm text-ink-700 dark:text-ink-300">
                    {data.cancel_at_period_end
                      ? t('usagePlan.endsOn', { date: formatDate(data.period_end, 'date') })
                      : t('usagePlan.renewsOn', { date: formatDate(data.period_end, 'date') })}
                  </p>
                ) : null}
                {subProvider === 'onvo' && data.can_manage ? (
                  <Button
                    className="mt-3"
                    variant={data.cancel_at_period_end ? 'primary' : 'secondary'}
                    disabled={onvoCancel.isPending}
                    onClick={() => onvoCancel.mutate(!data.cancel_at_period_end)}
                  >
                    {data.cancel_at_period_end
                      ? t('usagePlan.resumeSubscription')
                      : t('usagePlan.cancelAtPeriodEnd')}
                  </Button>
                ) : null}
              </div>
              {data.limits ? (
                <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-[13px]">
                  <dt className="flex items-center gap-1.5 text-ink-500">
                    <FileUp className="h-3.5 w-3.5" aria-hidden />
                    {t('usagePlan.maxDatasetSize')}
                  </dt>
                  <dd className="text-right font-medium text-ink-900 tabular-nums dark:text-ink-50">
                    {data.limits.max_dataset_bytes === null
                      ? t('usagePlan.unlimited')
                      : formatBytes(data.limits.max_dataset_bytes)}
                  </dd>
                  <dt className="flex items-center gap-1.5 text-ink-500">
                    <Cpu className="h-3.5 w-3.5" aria-hidden />
                    {t('usagePlan.gpuTraining')}
                  </dt>
                  <dd className="text-right font-medium text-ink-900 dark:text-ink-50">
                    {data.limits.gpu ? t('usagePlan.included') : t('usagePlan.notIncluded')}
                  </dd>
                </dl>
              ) : null}
            </div>
            {onvoCancel.error ? (
              <p role="alert" className="mt-3 text-sm text-danger-700 dark:text-danger-400">
                {errorMessage(onvoCancel.error)}
              </p>
            ) : null}
            {portal.error ? (
              <p role="alert" className="mt-3 text-sm text-danger-700 dark:text-danger-400">
                {errorMessage(portal.error)}
              </p>
            ) : null}
          </Card>

          <section aria-labelledby="usage-heading" className="space-y-3">
            <div className="flex items-center gap-1.5">
              <h2 id="usage-heading" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
                {t('usagePlan.usageHeading')}
              </h2>
              <HelpTip id="workspace.usage" />
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {data.usage.map((item) => (
                <UsageMeter key={item.key} item={item} />
              ))}
            </div>
            <p className="text-xs text-ink-500 dark:text-ink-400">
              {t('usagePlan.usageFootnote', {
                datasetBytes: formatBytes(data.dataset_bytes),
                artifactBytes: formatBytes(data.artifact_bytes),
              })}
              {data.storage_shared ? ` ${t('usagePlan.storageShared')}` : null}
            </p>
          </section>

          {data.billing_enabled && data.plans.length > 0 ? (
            <section aria-labelledby="plans-heading" className="space-y-3">
              <h2 id="plans-heading" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
                {t('usagePlan.plansHeading')}
              </h2>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                {data.plans.map((p) => (
                  <PlanCard
                    key={p.id}
                    plan={p}
                    data={data}
                    pending={upgrade.isPending}
                    onUpgrade={(id, provider) => upgrade.mutate({ plan: id, provider })}
                  />
                ))}
              </div>
              {upgrade.error ? (
                <p role="alert" className="text-sm text-danger-700 dark:text-danger-400">
                  {errorMessage(upgrade.error)}
                </p>
              ) : null}
              {data.payments_open === false ? (
                <p className="text-xs text-ink-500 dark:text-ink-400">{t('usagePlan.paymentsSoonNote')}</p>
              ) : null}
              {!data.can_manage ? (
                <p className="text-xs text-ink-500 dark:text-ink-400">
                  {t('usagePlan.onlyAdmins')}
                </p>
              ) : data.has_subscription ? (
                <p className="text-xs text-ink-500 dark:text-ink-400">
                  {subProvider === 'onvo' ? t('usagePlan.switchOnvo') : t('usagePlan.switchViaPortal')}
                </p>
              ) : null}
              <p className="text-xs text-ink-500 dark:text-ink-400">{t('usagePlan.licenseNote')}</p>
            </section>
          ) : null}

          {data.billing_enabled && data.can_manage ? <PaymentsList wsId={wsId} /> : null}

          {onvoCheckout ? (
            <OnvoPayDialog
              workspaceId={wsId}
              checkout={onvoCheckout}
              onClose={() => setOnvoCheckout(null)}
              onDone={(active) => {
                setNotice({ kind: active ? 'activated' : 'pending', plan: onvoCheckout.plan });
                setOnvoCheckout(null);
                refresh();
              }}
            />
          ) : null}
        </>
      ) : null}
    </div>
  );
}
