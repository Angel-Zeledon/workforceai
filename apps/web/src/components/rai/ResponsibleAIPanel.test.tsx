import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { RaiOverview } from '@/api/rai';
import { ResponsibleAIPanel } from './ResponsibleAIPanel';

const overviewMock = vi.fn();
const explainMock = vi.fn();
const cfMock = vi.fn();
const errorsMock = vi.fn();
const pdpMock = vi.fn();
const importanceMock = vi.fn();
const pdfMock = vi.fn();

vi.mock('@/api/rai', () => ({
  raiApi: {
    overview: (...a: unknown[]) => overviewMock(...a),
    explain: (...a: unknown[]) => explainMock(...a),
    counterfactuals: (...a: unknown[]) => cfMock(...a),
    errorAnalysis: (...a: unknown[]) => errorsMock(...a),
    pdp: (...a: unknown[]) => pdpMock(...a),
    importance: (...a: unknown[]) => importanceMock(...a),
    scorecardPdf: (...a: unknown[]) => pdfMock(...a),
  },
}));
vi.mock('@/api/downloads', () => ({ saveBlob: vi.fn(), fetchFile: vi.fn() }));

const OV: RaiOverview = {
  task: 'classification',
  target: 'approved',
  classes: ['no', 'yes'],
  holdout_rows: 200,
  features: [
    { name: 'income', kind: 'number', blocked: null, changeable: true, min: 0, max: 100 },
    { name: 'region', kind: 'choice', blocked: null, changeable: true, choices: ['north', 'south'] },
    { name: 'age', kind: 'number', blocked: 'protected', changeable: false, min: 18, max: 80 },
  ],
  samples: [
    { values: { income: 30, region: 'south', age: 33 }, actual: 'no' },
    { values: { income: 80, region: 'north', age: 51 }, actual: 'yes' },
  ],
  data_balance: {
    rows: 200,
    task: 'classification',
    target: {
      kind: 'classes',
      positive_class: 'yes',
      classes: [
        { value: 'no', n: 150, share: 0.75 },
        { value: 'yes', n: 50, share: 0.25 },
      ],
      imbalance_ratio: 3,
    },
    columns: [{ column: 'age', protected_like: true, groups: [], smallest_share: 0.04, rate_gap: 0.3, flag: true }],
    flags: ['age'],
    rate_kind: 'positive_rate',
  },
  fairness: { status: 'not_assessed', attributes: [] },
  uplift: { available: true, columns: ['got_offer'], run_id: 'r1', route: '/runs/r1/uplift' },
  monitoring: null,
  stored_importance: null,
};

function mount(onOpenTab?: (t: 'fairness' | 'uplift') => void) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ResponsibleAIPanel runId="r1" trialId="t1" onOpenTab={onOpenTab} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  overviewMock.mockResolvedValue(OV);
});

describe('<ResponsibleAIPanel>', () => {
  it('renders the overview, the class shares and the flagged columns', async () => {
    mount();
    expect(await screen.findByTestId('data-balance')).toHaveTextContent('75%');
    expect(screen.getByTestId('balance-flags')).toHaveTextContent('age');
    expect(screen.getByText('approved')).toBeInTheDocument();
    expect(screen.getByTestId('fairness-summary')).toHaveTextContent('Not checked');
  });

  it('draws one bar per input for the explained row', async () => {
    explainMock.mockResolvedValue({
      task: 'classification',
      classes: ['no', 'yes'],
      explanations: [
        {
          index: 0,
          class: 'yes',
          value: 0.2,
          base_value: 0.25,
          method: 'tree',
          exact: true,
          additivity_gap: 0,
          contributions: [
            { feature: 'income', value: 30, contribution: -0.2 },
            { feature: 'region', value: 'south', contribution: 0.1 },
            { feature: '(other)', value: null, contribution: 0.05, features: ['age'] },
          ],
        },
      ],
    });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Explain this row' }));
    const bars = await screen.findByTestId('contribution-bars');
    expect(within(bars).getAllByTestId('contribution-row')).toHaveLength(3);
    expect(bars).toHaveTextContent('income');
    expect(bars).toHaveTextContent('All other inputs (1)');
    expect(explainMock).toHaveBeenCalledWith('r1', 't1', { sample_indexes: [0], class: 'yes' });
  });

  it('lists counterfactual changes for the chosen row', async () => {
    cfMock.mockResolvedValue({
      goal: { class: 'yes' },
      current_prediction: 'no',
      already: false,
      found: true,
      truncated: false,
      evaluated: 40,
      immutable: ['age'],
      changeable: ['income', 'region'],
      counterfactuals: [
        { changes: [{ feature: 'income', from: 30, to: 62 }], n_changes: 1, prediction: 'yes', cost: 0.3, text: { en: '', es: '' } },
      ],
    });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Find examples' }));
    const list = await screen.findByTestId('cf-results');
    expect(within(list).getByTestId('cf-change')).toHaveTextContent('income');
    expect(list).toHaveTextContent('62');
    expect(cfMock.mock.calls[0]![2]).toMatchObject({ row: OV.samples[0]!.values, goal: { class: 'yes' }, max_changes: 3 });
  });

  it('keeps protected inputs fixed and labelled in the counterfactual form', async () => {
    mount();
    const box = await screen.findByTestId('counterfactual-search');
    expect(within(box).getByRole('checkbox', { name: 'Keep age fixed' })).toBeDisabled();
    expect(within(box).getByText('Protected')).toBeInTheDocument();
  });

  it('shows the cohorts in plain words, worst first', async () => {
    errorsMock.mockResolvedValue({
      task: 'classification',
      rows: 200,
      errors: 30,
      error_rate: 0.15,
      error_definition: { kind: 'misclassified' },
      features: ['income', 'region'],
      nodes: [],
      cohorts: [
        { node: 2, conditions: [{ feature: 'income', op: 'gt', value: 70 }], n: 60, share: 0.3, errors: 6, error_rate: 0.1, coverage: 0.2, lift: 0.7 },
        { node: 3, conditions: [{ feature: 'region', op: 'in', values: ['south'] }], n: 40, share: 0.2, errors: 16, error_rate: 0.4, coverage: 0.5, lift: 2.7 },
      ],
      heatmap: { x: 'region', y: null, x_bins: ['north', 'south'], y_bins: ['(all)'], cells: [{ x: 0, y: 0, n: 100, errors: 5, error_rate: 0.05 }, { x: 1, y: 0, n: 100, errors: 25, error_rate: 0.25 }] },
    });
    const user = userEvent.setup();
    mount();
    await user.click(await screen.findByRole('button', { name: 'Analyze errors' }));
    const cohorts = await screen.findAllByTestId('error-cohort');
    expect(cohorts[0]).toHaveTextContent('region is one of south');
    expect(cohorts[1]).toHaveTextContent('income is above 70');
    expect(screen.getByTestId('error-overall')).toHaveTextContent('15%');
    expect(screen.getByTestId('error-heatmap')).toBeInTheDocument();
  });

  it('shows the treatment-effect note only when the data has an action column', async () => {
    const onOpen = vi.fn();
    const user = userEvent.setup();
    mount(onOpen);
    expect(await screen.findByTestId('uplift-note')).toHaveTextContent('got_offer');
    await user.click(screen.getByRole('button', { name: 'Open treatment effect' }));
    expect(onOpen).toHaveBeenCalledWith('uplift');
  });

  it('hides the treatment-effect note when there is none', async () => {
    overviewMock.mockResolvedValue({ ...OV, uplift: { available: false, columns: [], run_id: 'r1', route: null } });
    mount();
    await screen.findByTestId('data-balance');
    await waitFor(() => expect(screen.queryByTestId('uplift-note')).not.toBeInTheDocument());
  });

  it('downloads the scorecard in the chosen language', async () => {
    pdfMock.mockResolvedValue({ blob: new Blob(['%PDF']) });
    const user = userEvent.setup();
    mount();
    await user.selectOptions(await screen.findByLabelText('Language'), 'es');
    await user.click(screen.getByRole('button', { name: 'Download scorecard (PDF)' }));
    await waitFor(() => expect(pdfMock).toHaveBeenCalledWith('r1', 't1', 'es'));
  });
});
