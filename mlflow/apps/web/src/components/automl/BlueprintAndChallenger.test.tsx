import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { automlApi, type Blueprint } from '@/api/automl';
import { deploymentsApi } from '@/api/endpoints';
import { BlueprintView } from './BlueprintView';
import { ChallengerDialog } from './ChallengerDialog';
import { TrialTools } from './TrialTools';

vi.mock('@/api/automl', () => ({ automlApi: { blueprint: vi.fn(), challenger: vi.fn() } }));
vi.mock('@/api/endpoints', () => ({ deploymentsApi: { list: vi.fn() } }));

const bp: Blueprint = {
  truncated: false,
  model: null,
  nodes: [
    { id: 'n0', kind: 'input', label: 'input', cls: 'input', module: '', params: {}, columns: null },
    { id: 'n1', kind: 'impute', label: 'SimpleImputer', cls: 'SimpleImputer', module: 'sklearn', params: { strategy: 'median' }, columns: ['age', 'income'] },
    { id: 'n2', kind: 'model', label: 'LogisticRegression', cls: 'LogisticRegression', module: 'sklearn', params: {}, columns: null },
    { id: 'n3', kind: 'output', label: 'prediction', cls: 'output', module: '', params: {}, columns: null },
  ],
  edges: [
    { source: 'n0', target: 'n1' },
    { source: 'n1', target: 'n2' },
    { source: 'n2', target: 'n3' },
  ],
};

function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('BlueprintView', () => {
  beforeEach(() => vi.clearAllMocks());

  it('loads on demand and shows the settings of a clicked step', async () => {
    vi.mocked(automlApi.blueprint).mockResolvedValue(bp);
    wrap(<BlueprintView runId="r1" trialId="t1" />);
    expect(automlApi.blueprint).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: /^show$/i }));
    expect(await screen.findByTestId('blueprint-graph')).toBeInTheDocument();
    expect(automlApi.blueprint).toHaveBeenCalledWith('r1', 't1');
    await userEvent.click(screen.getByTestId('bp-node-n1'));
    expect(screen.getByText('median')).toBeInTheDocument();
    expect(screen.getByText(/age, income/)).toBeInTheDocument();
  });

  it('shows a readable error', async () => {
    vi.mocked(automlApi.blueprint).mockRejectedValue(new Error('no'));
    wrap(<BlueprintView runId="r1" trialId="t1" />);
    await userEvent.click(screen.getByRole('button', { name: /^show$/i }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});

describe('ChallengerDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(deploymentsApi.list).mockResolvedValue([
      { id: 'd1', endpoint_slug: 'churn-live', status: 'active' },
      { id: 'd2', endpoint_slug: 'old', status: 'archived' },
    ] as never);
  });

  it('sends the deployment and mode, then confirms', async () => {
    vi.mocked(automlApi.challenger).mockResolvedValue({ challenger: { id: 'c1', mode: 'split' }, pipeline_id: 'p1', promoted: true });
    wrap(<ChallengerDialog runId="r1" trialId="t1" workspaceId="w1" onClose={() => undefined} />);
    const add = screen.getByRole('button', { name: /add challenger/i });
    expect(add).toBeDisabled();
    await screen.findByRole('option', { name: 'churn-live' });
    expect(screen.queryByRole('option', { name: 'old' })).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText(/^deployment$/i), 'd1');
    await userEvent.selectOptions(screen.getByLabelText(/how it runs/i), 'split');
    const pct = screen.getByLabelText(/share of requests/i);
    await userEvent.clear(pct);
    await userEvent.type(pct, '20');
    await userEvent.click(add);
    expect(automlApi.challenger).toHaveBeenCalledWith('r1', 't1', { deployment_id: 'd1', mode: 'split', split_percent: 20 });
    expect(await screen.findByRole('status')).toHaveTextContent(/saved to the registry/i);
  });

  it('blocks a share outside 1 to 100 and shows server errors', async () => {
    vi.mocked(automlApi.challenger).mockRejectedValue(new Error('boom'));
    wrap(<ChallengerDialog runId="r1" trialId="t1" workspaceId="w1" onClose={() => undefined} />);
    await screen.findByRole('option', { name: 'churn-live' });
    await userEvent.selectOptions(screen.getByLabelText(/^deployment$/i), 'd1');
    await userEvent.selectOptions(screen.getByLabelText(/how it runs/i), 'split');
    const pct = screen.getByLabelText(/share of requests/i);
    await userEvent.clear(pct);
    await userEvent.type(pct, '150');
    expect(screen.getByRole('button', { name: /add challenger/i })).toBeDisabled();
    await userEvent.clear(pct);
    await userEvent.type(pct, '10');
    await userEvent.click(screen.getByRole('button', { name: /add challenger/i }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});

describe('TrialTools', () => {
  it('hides the challenger button for readers and forecasting models', () => {
    const { rerender } = wrap(<TrialTools runId="r" trialId="t" workspaceId="w" canEdit={false} canChallenge />);
    expect(screen.queryByRole('button', { name: /add as challenger/i })).toBeNull();
    rerender(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <TrialTools runId="r" trialId="t" workspaceId="w" canEdit canChallenge={false} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.queryByRole('button', { name: /add as challenger/i })).toBeNull();
  });
});
