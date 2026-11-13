/**
 * /workspaces/:wsId/billing — the workspace's plan, its limits and real
 * usage counts from the API. When the server has no Stripe keys the plan
 * is "Self-hosted — no limits" and no upgrade actions are shown. Only
 * workspace owners / admins (server-decided `can_manage`) see Upgrade and
 * Manage billing.
 */

import type { ComponentType } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import {
  Activity,
  Check,
  CircleCheck,
  Cpu,
  CreditCard,
  Database,
  ExternalLink,
  FileUp,
  HardDrive,
  Infinity as InfinityIcon,
  Info,
  Server,
  Users,
} from 'lucide-react';
import { billingApi, workspacesApi } from '@/api/endpoints';
import { errorMessage } from '@/api/client';
import type { BillingOverview, PlanLimits, PlanOption, UsageItem } from '@/api/types';
import { PageHeader } from '@/components/ui/PageHeader';
import { Card } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { formatBytes } from '@/pages/usagePlan.helpers';

function formatValue(value: number, unit: UsageItem['unit']): string {
  return unit === 'bytes' ? formatBytes(value) : value.toLocaleString();
}

const USAGE_ICONS: Record<UsageItem['key'], ComponentType<{ className?: string }>> = {
  datasets: Database,
  storage: HardDrive,
  concurrent_trials: Activity,
  members: Users,
};

function meterTone(ratio: number): string {
  if (ratio >= 1) return 'bg-red-500';
  if (ratio >= 0.8) return 'bg-amber-500';
  return 'bg-accent-600';
}

function UsageMeter({ item }: { item: UsageItem }) {
  const Icon = USAGE_ICONS[item.key];
  const limited = item.max !== null;
  const ratio = limited ? (item.max === 0 ? 1 : item.current / (item.max as number)) : 0;
  const pct = Math.min(100, Math.round(ratio * 100));
  return (
    <div className="rounded-xl border border-[#ececef] bg-white p-3.5 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2 text-sm font-medium text-ink-800 dark:text-ink-100">
          <Icon className="h-4 w-4 shrink-0 text-ink-500" aria-hidden />
          <span className="truncate">{item.label}</span>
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
              <span className="sr-only">Unlimited</span>
            </span>
          )}
        </div>
      </div>
      {limited ? (
        <div
          role="meter"
          aria-label={`${item.label} usage`}
          aria-valuemin={0}
          aria-valuemax={item.max as number}
          aria-valuenow={item.current}
          className="mt-3 h-1.5 overflow-hidden rounded-full bg-ink-100 dark:bg-ink-800"
        >
          <div className={`h-full rounded-full ${meterTone(ratio)}`} style={{ width: `${pct}%` }} />
        </div>
      ) : (
        <p className="mt-2 text-xs text-ink-500">No limit</p>
      )}
    </div>
  );
}

function limitLines(l: PlanLimits): string[] {
  const n = (v: number | null, what: string) => (v === null ? `Unlimited ${what}` : `${v.toLocaleString()} ${what}`);
  const b = (v: number | null, what: string) => (v === null ? `Unlimited ${what}` : `${formatBytes(v)} ${what}`);
  return [
    n(l.max_datasets, 'datasets'),
    b(l.max_dataset_bytes, 'per dataset'),
    b(l.max_storage_bytes, 'storage'),
    n(l.max_concurrent_trials, 'concurrent trials'),
    n(l.max_members, 'members'),
    l.gpu ? 'GPU training' : 'CPU training only',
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
  onUpgrade: (id: 'pro' | 'team') => void;
  pending: boolean;
}) {
  const canBuy =
    data.can_manage && plan.purchasable && !plan.is_current && !data.has_subscription && plan.id !== 'free';
  return (
    <section
      className={`flex flex-col rounded-xl border bg-white p-4 dark:bg-ink-900 ${
        plan.is_current
          ? 'border-accent-500 ring-1 ring-accent-500/30'
          : 'border-[#ececef] dark:border-ink-800'
      }`}
      aria-label={`${plan.label} plan`}
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ink-900 dark:text-ink-50">{plan.label}</h3>
        {plan.is_current ? (
          <span className="inline-flex items-center gap-1 rounded-full bg-accent-50 px-2 py-0.5 text-xs font-medium text-accent-700 dark:bg-accent-950 dark:text-accent-300">
            <CircleCheck className="h-3.5 w-3.5" aria-hidden />
            Current plan
          </span>
        ) : null}
      </div>
      {plan.price_label ? (
        <p className="mt-1 text-xs text-ink-500 dark:text-ink-400">{plan.price_label}</p>
      ) : null}
      <ul className="mt-3 flex-1 space-y-1.5 text-[13px] text-ink-700 dark:text-ink-300">
        {limitLines(plan.limits).map((line) => (
          <li key={line} className="flex items-start gap-2">
            <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-600" aria-hidden />
            <span>{line}</span>
          </li>
        ))}
      </ul>
      {canBuy ? (
        <Button
          variant="primary"
          className="mt-4 w-full"
          disabled={pending}
          onClick={() => onUpgrade(plan.id as 'pro' | 'team')}
        >
          Upgrade to {plan.label}
        </Button>
      ) : null}
    </section>
  );
}

export function UsagePlan() {
  const { wsId = '' } = useParams<{ wsId: string }>();
  const [params] = useSearchParams();
  const checkout = params.get('checkout');

  const ws = useQuery({
    queryKey: ['workspaces', wsId],
    queryFn: () => workspacesApi.get(wsId),
    enabled: !!wsId,
  });
  const billing = useQuery({
    queryKey: ['billing', wsId],
    queryFn: () => billingApi.get(wsId),
    enabled: !!wsId,
  });

  const upgrade = useMutation({
    mutationFn: (plan: 'pro' | 'team') => billingApi.checkout(wsId, plan),
    onSuccess: ({ url }) => window.location.assign(url),
  });
  const portal = useMutation({
    mutationFn: () => billingApi.portal(wsId),
    onSuccess: ({ url }) => window.location.assign(url),
  });

  const data = billing.data;
  const selfHosted = data?.plan === 'self_hosted';

  return (
    <div className="space-y-6">
      <PageHeader
        title="Usage & plan"
        subtitle={
          selfHosted
            ? 'This server runs without plan limits.'
            : "Your workspace's plan, its limits and what you are using now."
        }
        breadcrumb={
          <nav className="mb-2 text-xs text-ink-500">
            <Link to="/" className="hover:text-ink-900 dark:hover:text-ink-100">
              Workspaces
            </Link>
            <span className="mx-1">/</span>
            <Link to={`/workspaces/${wsId}`} className="hover:text-ink-900 dark:hover:text-ink-100">
              {ws.data?.name ?? 'Workspace'}
            </Link>
            <span className="mx-1">/</span>
            <span>Usage &amp; plan</span>
          </nav>
        }
        actions={
          data?.can_manage && data.has_subscription ? (
            <Button icon={ExternalLink} onClick={() => portal.mutate()} disabled={portal.isPending}>
              Manage billing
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
          <span>Checkout complete. Your plan changes as soon as Stripe confirms the subscription.</span>
        </div>
      ) : null}

      {billing.isLoading ? <p className="text-sm text-ink-500">Loading…</p> : null}
      {billing.error ? (
        <p role="alert" className="text-sm text-red-600">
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
                <span>Current plan</span>
              </>
            }
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <p className="text-lg font-semibold text-ink-900 dark:text-ink-50">
                  {selfHosted ? 'Self-hosted — no limits' : data.plan_label}
                </p>
                <p className="mt-0.5 text-sm text-ink-500 dark:text-ink-400">
                  {selfHosted
                    ? 'Hosted billing is not configured on this server, so every quota is off.'
                    : data.plan_status
                      ? `Subscription status: ${data.plan_status}`
                      : data.plan === 'free'
                        ? 'No paid subscription.'
                        : null}
                </p>
              </div>
              {data.limits ? (
                <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-[13px]">
                  <dt className="flex items-center gap-1.5 text-ink-500">
                    <FileUp className="h-3.5 w-3.5" aria-hidden />
                    Max dataset size
                  </dt>
                  <dd className="text-right font-medium text-ink-900 tabular-nums dark:text-ink-50">
                    {data.limits.max_dataset_bytes === null
                      ? 'Unlimited'
                      : formatBytes(data.limits.max_dataset_bytes)}
                  </dd>
                  <dt className="flex items-center gap-1.5 text-ink-500">
                    <Cpu className="h-3.5 w-3.5" aria-hidden />
                    GPU training
                  </dt>
                  <dd className="text-right font-medium text-ink-900 dark:text-ink-50">
                    {data.limits.gpu ? 'Included' : 'Not included'}
                  </dd>
                </dl>
              ) : null}
            </div>
            {portal.error ? (
              <p role="alert" className="mt-3 text-sm text-red-600">
                {errorMessage(portal.error)}
              </p>
            ) : null}
          </Card>

          <section aria-labelledby="usage-heading" className="space-y-3">
            <h2 id="usage-heading" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
              Usage
            </h2>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {data.usage.map((item) => (
                <UsageMeter key={item.key} item={item} />
              ))}
            </div>
            <p className="text-xs text-ink-500 dark:text-ink-400">
              Storage counts uploaded datasets ({formatBytes(data.dataset_bytes)}) and trained model
              artifacts ({formatBytes(data.artifact_bytes)}). Concurrent trials are queued or running
              now.
            </p>
          </section>

          {data.billing_enabled && data.plans.length > 0 ? (
            <section aria-labelledby="plans-heading" className="space-y-3">
              <h2 id="plans-heading" className="text-sm font-semibold text-ink-900 dark:text-ink-50">
                Plans
              </h2>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                {data.plans.map((p) => (
                  <PlanCard
                    key={p.id}
                    plan={p}
                    data={data}
                    pending={upgrade.isPending}
                    onUpgrade={(id) => upgrade.mutate(id)}
                  />
                ))}
              </div>
              {upgrade.error ? (
                <p role="alert" className="text-sm text-red-600">
                  {errorMessage(upgrade.error)}
                </p>
              ) : null}
              {!data.can_manage ? (
                <p className="text-xs text-ink-500 dark:text-ink-400">
                  Only workspace owners and admins can change the plan.
                </p>
              ) : data.has_subscription ? (
                <p className="text-xs text-ink-500 dark:text-ink-400">
                  To switch or cancel your subscription, use Manage billing.
                </p>
              ) : null}
            </section>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
