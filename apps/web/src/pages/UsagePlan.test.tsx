import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { UsagePlan } from './UsagePlan';
import { formatBytes } from './usagePlan.helpers';
import type { BillingOverview, PlanLimits } from '@/api/types';

const getMock = vi.fn();
const checkoutMock = vi.fn();
const portalMock = vi.fn();
const paymentsMock = vi.fn();
const onvoCheckoutMock = vi.fn();
const onvoConfirmMock = vi.fn();
const onvoCancelMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  billingApi: {
    get: (ws: string) => getMock(ws),
    checkout: (ws: string, plan: string) => checkoutMock(ws, plan),
    portal: (ws: string) => portalMock(ws),
    payments: (ws: string) => paymentsMock(ws),
    onvoCheckout: (ws: string, plan: string) => onvoCheckoutMock(ws, plan),
    onvoConfirm: (ws: string, sub: string) => onvoConfirmMock(ws, sub),
    onvoCancel: (ws: string, cancel: boolean) => onvoCancelMock(ws, cancel),
  },
  workspacesApi: {
    get: () =>
      Promise.resolve({ id: 'ws-1', name: 'Demo', description: null, created_at: '', created_by: 'u' }),
  },
}));

function wrap(path = '/workspaces/ws-1/billing') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId/billing" element={<UsagePlan />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

const FREE: PlanLimits = {
  max_dataset_bytes: 25 * 1024 * 1024,
  max_datasets: 10,
  max_concurrent_trials: 25,
  max_storage_bytes: 1024 ** 3,
  max_members: 3,
  gpu: false,
};

const SELF_HOSTED: BillingOverview = {
  workspace_id: 'ws-1',
  plan: 'self_hosted',
  plan_label: 'Self-hosted',
  plan_status: null,
  billing_enabled: false,
  can_manage: false,
  has_subscription: false,
  limits: null,
  usage: [
    { key: 'datasets', label: 'Datasets', current: 4, max: null, unit: 'count' },
    { key: 'storage', label: 'Storage', current: 2048, max: null, unit: 'bytes' },
    { key: 'concurrent_trials', label: 'Concurrent trials', current: 0, max: null, unit: 'count' },
    { key: 'members', label: 'Members', current: 2, max: null, unit: 'count' },
  ],
  artifact_bytes: 1024,
  dataset_bytes: 1024,
  plans: [],
  providers: [],
  subscription_provider: null,
  period_end: null,
  cancel_at_period_end: false,
  onvo_mode: null,
};

function hosted(overrides: Partial<BillingOverview> = {}): BillingOverview {
  return {
    ...SELF_HOSTED,
    plan: 'free',
    plan_label: 'Free',
    billing_enabled: true,
    can_manage: true,
    providers: ['stripe'],
    limits: FREE,
    usage: [
      { key: 'datasets', label: 'Datasets', current: 9, max: 10, unit: 'count' },
      { key: 'storage', label: 'Storage', current: 2048, max: 1024 ** 3, unit: 'bytes' },
      { key: 'concurrent_trials', label: 'Concurrent trials', current: 0, max: 25, unit: 'count' },
      { key: 'members', label: 'Members', current: 3, max: 3, unit: 'count' },
    ],
    plans: [
      { id: 'free', label: 'Free', price_label: null, limits: FREE, is_current: true, purchasable: false, providers: [] },
      {
        id: 'pro',
        label: 'Pro',
        price_label: 'Price set by operator',
        limits: { ...FREE, gpu: true },
        is_current: false,
        purchasable: true,
        providers: ['stripe'],
      },
      {
        id: 'team',
        label: 'Team',
        price_label: 'Price set by operator',
        limits: { ...FREE, gpu: true },
        is_current: false,
        purchasable: true,
        providers: ['stripe'],
      },
    ],
    ...overrides,
  };
}

let assign: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  paymentsMock.mockResolvedValue([]);
  assign = vi.fn();
  vi.stubGlobal('location', { ...window.location, assign });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('<UsagePlan>', () => {
  it('self-hosted: says there are no limits and offers no upgrade', async () => {
    getMock.mockResolvedValue(SELF_HOSTED);
    render(wrap());
    expect(await screen.findByText('Self-hosted — no limits')).toBeInTheDocument();
    expect(screen.getByText('4')).toBeInTheDocument();
    expect(screen.queryByRole('meter')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /upgrade/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /manage billing/i })).not.toBeInTheDocument();
    expect(screen.queryByText('Plans')).not.toBeInTheDocument();
  });

  it('hosted: shows real usage meters and upgrades through checkout', async () => {
    getMock.mockResolvedValue(hosted());
    checkoutMock.mockResolvedValue({ url: 'https://checkout.example/s' });
    render(wrap());
    const meters = await screen.findAllByRole('meter');
    expect(meters).toHaveLength(4);
    const datasets = screen.getByRole('meter', { name: 'Datasets usage' });
    expect(datasets).toHaveAttribute('aria-valuenow', '9');
    expect(datasets).toHaveAttribute('aria-valuemax', '10');
    const free = screen.getByRole('region', { name: 'Free plan' });
    expect(within(free).getByText('Current plan')).toBeInTheDocument();
    expect(within(free).queryByRole('button')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Upgrade to Pro' }));
    await waitFor(() => expect(checkoutMock).toHaveBeenCalledWith('ws-1', 'pro'));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://checkout.example/s'));
  });

  it('payments not open: plans stay visible with contact sales instead of Buy', async () => {
    const plans = hosted().plans.map((p) => ({ ...p, purchasable: false, providers: [] }));
    getMock.mockResolvedValue(
      hosted({
        plans,
        providers: ['onvo'],
        onvo_mode: 'test',
        payments_open: false,
        sales_email: 'ventas@example.com',
        storage_shared: true,
      }),
    );
    render(wrap());
    const links = await screen.findAllByRole('link', { name: 'Contact sales' });
    expect(links.length).toBe(plans.filter((p) => p.id !== 'free').length);
    for (const a of links) expect(a).toHaveAttribute('href', 'mailto:ventas@example.com');
    expect(screen.getAllByText('Payments open soon').length).toBe(links.length);
    expect(screen.queryByRole('button', { name: /upgrade|pay/i })).not.toBeInTheDocument();
    expect(screen.getByText(/shared by all the free workspaces/)).toBeInTheDocument();
  });

  it('hosted, not an owner/admin: no upgrade or manage buttons', async () => {
    getMock.mockResolvedValue(hosted({ can_manage: false, has_subscription: true }));
    render(wrap());
    expect(
      await screen.findByText('Only workspace owners and admins can change the plan.'),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /upgrade/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /manage billing/i })).not.toBeInTheDocument();
  });

  it('subscribed admin: manage billing opens the portal, no upgrade buttons', async () => {
    getMock.mockResolvedValue(
      hosted({
        plan: 'pro',
        plan_label: 'Pro',
        has_subscription: true,
        plan_status: 'active',
        subscription_provider: 'stripe',
      }),
    );
    portalMock.mockResolvedValue({ url: 'https://portal.example/p' });
    render(wrap('/workspaces/ws-1/billing?checkout=success'));
    expect(await screen.findByText(/Checkout complete/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /upgrade/i })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Manage billing' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('https://portal.example/p'));
  });

  it('ONVO: pays in ONVO\'s frame and applies only what the server confirms', async () => {
    const onvoPlans = hosted().plans.map((p) => ({
      ...p,
      providers: p.id === 'free' ? [] : (['onvo'] as const).slice(),
    }));
    getMock.mockResolvedValue(hosted({ providers: ['onvo'], onvo_mode: 'test', plans: onvoPlans }));
    onvoCheckoutMock.mockResolvedValue({
      provider: 'onvo',
      plan: 'pro',
      public_key: 'onvo_test_publishable_key_x',
      subscription_id: 'cmsub0001',
      customer_id: 'cmcust0001',
      sdk_url: 'https://sdk.onvopay.com/sdk.js',
      mode: 'test',
    });
    onvoConfirmMock.mockResolvedValue({
      outcome: 'applied',
      plan: 'pro',
      plan_status: 'active',
      cancel_at_period_end: false,
      period_end: '2026-12-22T00:00:00Z',
    });
    let opts: { onSuccess: (d: unknown) => void; subscriptionId: string; publicKey: string } | null =
      null;
    const render_ = vi.fn();
    window.onvo = {
      pay: (o) => {
        opts = o;
        return { render: render_ };
      },
    };
    render(wrap());
    await userEvent.click(await screen.findByRole('button', { name: 'Upgrade to Pro' }));
    await waitFor(() => expect(onvoCheckoutMock).toHaveBeenCalledWith('ws-1', 'pro'));
    const dialog = await screen.findByRole('dialog', { name: 'Pay by card' });
    expect(within(dialog).getByText(/Test mode/)).toBeInTheDocument();
    await waitFor(() => expect(render_).toHaveBeenCalledWith('#onvo-pay-frame'));
    expect(opts!.subscriptionId).toBe('cmsub0001');
    expect(opts!.publicKey).toBe('onvo_test_publishable_key_x');
    expect(checkoutMock).not.toHaveBeenCalled();
    opts!.onSuccess({});
    expect(await screen.findByText('Payment confirmed. Your workspace is now on the Pro plan.')).toBeInTheDocument();
    expect(onvoConfirmMock).toHaveBeenCalledWith('ws-1', 'cmsub0001');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    delete window.onvo;
  });

  it('ONVO subscriber: renewal date, cancel at period end and the payments list', async () => {
    getMock.mockResolvedValue(
      hosted({
        plan: 'pro',
        plan_label: 'Pro',
        plan_status: 'active',
        has_subscription: true,
        providers: ['onvo'],
        subscription_provider: 'onvo',
        period_end: '2026-12-22T00:00:00Z',
      }),
    );
    paymentsMock.mockResolvedValue([
      {
        id: 'p1',
        provider: 'onvo',
        plan: 'pro',
        plan_label: 'Pro',
        status: 'paid',
        amount_minor: 4900,
        currency: 'USD',
        paid_at: '2026-11-22T10:00:00Z',
        period_end: '2026-12-22T00:00:00Z',
      },
    ]);
    onvoCancelMock.mockResolvedValue({});
    render(wrap());
    expect(await screen.findByText('Billed through ONVO Pay')).toBeInTheDocument();
    expect(screen.getByText(/^Renews on/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Manage billing' })).not.toBeInTheDocument();
    const payments = await screen.findByRole('table');
    expect(within(payments).getByText('$49.00')).toBeInTheDocument();
    expect(within(payments).getByText('Paid')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel at period end' }));
    await waitFor(() => expect(onvoCancelMock).toHaveBeenCalledWith('ws-1', true));
  });

  it('both providers: one button per provider', async () => {
    const both = hosted().plans.map((p) => ({
      ...p,
      providers: p.id === 'free' ? [] : (['stripe', 'onvo'] as const).slice(),
    }));
    getMock.mockResolvedValue(hosted({ providers: ['stripe', 'onvo'], plans: both }));
    render(wrap());
    const pro = await screen.findByRole('region', { name: 'Pro plan' });
    expect(within(pro).getByRole('button', { name: /Pay with Stripe/ })).toBeInTheDocument();
    expect(within(pro).getByRole('button', { name: /Pay by card/ })).toBeInTheDocument();
  });

  it('formats bytes in binary units', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1536)).toBe('1.50 KB');
    expect(formatBytes(25 * 1024 * 1024)).toBe('25.0 MB');
  });
});
