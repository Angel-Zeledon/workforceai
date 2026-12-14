import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ImpactPanel } from './ImpactPanel';
import { ImpactLine } from './ImpactLine';
import type { TrialImpact } from './impactMath';

const getRun = vi.fn();
const getImpact = vi.fn();
const stateGet = vi.fn();
const statePut = vi.fn();

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    get: (id: string) => getRun(id),
    trialImpact: (r: string, t: string, p?: string) => getImpact(r, t, p),
  },
}));
vi.mock('@/api/decision', () => ({
  decisionApi: { get: () => Promise.resolve({ saved: false }), save: () => Promise.resolve({ saved: true }) },
}));
vi.mock('@/api/projectState', () => ({
  projectStateApi: {
    get: (p: string, k: string) => stateGet(p, k),
    put: (p: string, k: string, v: object) => statePut(p, k, v),
  },
}));

const CLASSIFICATION: TrialImpact = {
  task: 'classification',
  kind: 'classification',
  rows_scored: 100,
  rows_total: 100,
  classification: {
    classes: ['no', 'yes'],
    positive_class: 'yes',
    thresholds: [0, 0.5, 1],
    tp: [10, 8, 0],
    fp: [90, 18, 0],
    n_pos: 10,
    n_neg: 90,
    baseline: { tp: 0, fp: 0 },
  },
};

const SAVED = { v: 1, currency: 'USD', cases: '1000', value: '100', actCost: '5', missCost: '20', successPct: '100' };

function mount(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

beforeEach(() => {
  vi.clearAllMocks();
  getRun.mockResolvedValue({
    id: 'r1',
    project_id: 'p1',
    experiment_id: 'e1',
    pipeline_spec_id: 's1',
    snapshot: { task: 'classification' },
  });
  getImpact.mockResolvedValue(CLASSIFICATION);
  stateGet.mockResolvedValue({ key: 'impact:s1', value: null, updated_at: null });
  statePut.mockResolvedValue({});
});

describe('<ImpactPanel>', () => {
  it('asks for the numbers first, with a help tip on every input', async () => {
    mount(<ImpactPanel runId="r1" trialId="t1" />);
    expect(await screen.findByText(/enter how many cases/i)).toBeInTheDocument();
    for (const name of [/^cases per month$/i, /^value of catching a real case$/i, /^cost of acting on someone$/i, /^cost of missing a real case$/i, /^success rate of the action$/i, /^currency$/i]) {
      expect(screen.getByLabelText(name)).toBeInTheDocument();
    }
    expect(screen.getAllByRole('button', { name: /about/i }).length).toBeGreaterThanOrEqual(6);
  });

  it('shows the estimate, the best threshold, the people and the honest note', async () => {
    stateGet.mockResolvedValue({ key: 'impact:s1', value: SAVED, updated_at: 'x' });
    mount(<ImpactPanel runId="r1" trialId="t1" />);
    expect((await screen.findAllByText('$6,300')).length).toBeGreaterThan(0);
    expect(screen.getByText(/estimate from your numbers and 100 test rows/i)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /net value by decision threshold/i })).toBeInTheDocument();
    expect(screen.getByText(/recommendation only/i)).toBeInTheDocument();
    // small holdout: a plain warning
    expect(screen.getByRole('note')).toHaveTextContent(/test set is small/i);
    expect(screen.getByRole('button', { name: /copy summary/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /download csv/i })).toBeInTheDocument();
  });

  it('saves what is typed under the pipeline key', async () => {
    const user = userEvent.setup();
    mount(<ImpactPanel runId="r1" trialId="t1" />);
    await user.type(await screen.findByLabelText(/^cases per month$/i), '500');
    await waitFor(() => expect(statePut).toHaveBeenCalled(), { timeout: 3000 });
    const [project, key, value] = statePut.mock.calls.at(-1)!;
    expect([project, key]).toEqual(['p1', 'impact:s1']);
    expect(value).toMatchObject({ cases: '500', currency: 'USD' });
  });

  it('says why clustering is not available and asks the API nothing', async () => {
    getRun.mockResolvedValue({ id: 'r1', project_id: 'p1', experiment_id: 'e1', snapshot: { task: 'clustering' } });
    mount(<ImpactPanel runId="r1" trialId="t1" />);
    expect(await screen.findByText(/not available for clustering/i)).toBeInTheDocument();
    expect(getImpact).not.toHaveBeenCalled();
  });
});

describe('<ImpactLine>', () => {
  const line = (
    <ImpactLine runId="r1" trialId="t1" task="classification" projectId="p1" pipelineId="s1" experimentId="e1" />
  );
  it('shows nothing until the numbers are set', async () => {
    mount(line);
    await waitFor(() => expect(stateGet).toHaveBeenCalled());
    expect(screen.queryByTestId('impact-line')).toBeNull();
    expect(getImpact).not.toHaveBeenCalled();
  });
  it('shows the monthly impact once configured', async () => {
    stateGet.mockResolvedValue({ key: 'impact:s1', value: SAVED, updated_at: 'x' });
    mount(line);
    expect(await screen.findByTestId('impact-line')).toHaveTextContent(/\$6,300/);
    expect(screen.getByTestId('impact-line')).toHaveTextContent(/100 test rows/);
  });
});
