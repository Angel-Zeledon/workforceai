import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { UpliftPanel } from './UpliftPanel';
import { csv, csvCell } from './upliftCsv';
import type { UpliftOptions, UpliftResult } from './upliftTypes';

const getOptions = vi.fn();
const runIt = vi.fn();

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    upliftOptions: (r: string) => getOptions(r),
    runUplift: (r: string, b: unknown) => runIt(r, b),
  },
}));

const OPTIONS: UpliftOptions = {
  task: 'classification',
  target: 'bought',
  candidates: [{ column: 'discount', values: ['no', 'yes'], suggested_treated: 'yes' }],
  classes: ['no', 'yes'],
  default_positive_class: 'yes',
  limits: {
    min_group_rows: 100,
    limited_group_rows: 500,
    min_arm_share: 0.03,
    min_events: 20,
    max_rows: 50000,
    balance_auc_review: 0.6,
    balance_auc_refuse: 0.85,
  },
};

const RESULT: UpliftResult = {
  task: 'classification',
  method: 't_learner',
  model: 'gradient_boosting',
  outcome: { column: 'bought', kind: 'binary', positive_class: 'yes' },
  treatment: { column: 'discount', treated_value: 'yes', n_treated: 1500, n_control: 1500, treated_share: 0.5 },
  rows_used: 3000,
  folds: 3,
  balance: { auc: 0.52, verdict: 'ok' },
  average_effect: { treated: 0.2, control: 0.14, effect: 0.06, ci_low: 0.03, ci_high: 0.09, significant: true },
  curves: {
    fraction: [0, 0.25, 0.5, 0.75, 1],
    qini: [0, 90, 120, 100, 90],
    random: [0, 22, 45, 67, 90],
    uplift: [0, 0.2, 0.15, 0.1, 0.06],
  },
  qini_coefficient: 0.021,
  deciles: Array.from({ length: 10 }, (_, i) => ({
    decile: i + 1,
    n: 300,
    n_treated: 150,
    n_control: 150,
    predicted_uplift: 0.3 - i * 0.04,
    observed_uplift: i === 9 ? null : 0.3 - i * 0.04,
  })),
  segments: { persuadables: 0.3, sleeping_dogs: 0.05, neutral: 0.65 },
  segment_threshold: 0.02,
  targeting: {
    top_percent: 10,
    selected: 300,
    predicted_uplift: 0.28,
    observed_uplift: 0.27,
    gain_over_everyone: 0.21,
    n_treated: 150,
    n_control: 150,
    shown_columns: ['x1'],
    rows: [{ row: 7, uplift: 0.31, values: { x1: 1.25 } }],
  },
  economics: {
    value_per_outcome: 20,
    cost_per_contact: 2,
    best_fraction: 0.4,
    best_profit_per_1000: 410,
    contact_all_profit_per_1000: 200,
    curve: [{ fraction: 0, profit_per_1000: 0 }],
  },
  verdict: 'clear',
  warnings: [{ kind: 'small_groups', params: { rows: 500 } }],
};

function mount(preferTreatment?: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <UpliftPanel runId="r1" preferTreatment={preferTreatment} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getOptions.mockResolvedValue(OPTIONS);
  runIt.mockResolvedValue(RESULT);
});

describe('<UpliftPanel>', () => {
  it('explains what an experiment needs when no column splits the people in two', async () => {
    getOptions.mockResolvedValue({ ...OPTIONS, candidates: [] });
    mount();
    expect(await screen.findByText(/uplift needs an experiment/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /find who it helps/i })).not.toBeInTheDocument();
  });

  it('sends the choices and shows the verdict, curve, groups, money and targets', async () => {
    mount();
    await userEvent.click(await screen.findByRole('button', { name: /find who it helps/i }));
    await waitFor(() => expect(runIt).toHaveBeenCalled());
    expect(runIt).toHaveBeenCalledWith('r1', {
      treatment: 'discount',
      treated_value: 'yes',
      positive_class: 'yes',
      method: 't_learner',
      model: 'gradient_boosting',
      top_percent: 10,
      value_per_outcome: undefined,
      cost_per_contact: undefined,
    });
    expect(await screen.findByText(/targeting pays/i)).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /extra outcomes gained/i })).toBeInTheDocument();
    expect(screen.getAllByText('too few to say').length).toBe(1);
    expect(screen.getByText(/persuadables 30%/i)).toBeInTheDocument();
    expect(screen.getByText(/gives the best result/i)).toBeInTheDocument();
    expect(screen.getByText(/fewer than 500 rows/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /download the list/i })).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /about/i }).length).toBeGreaterThanOrEqual(3);
  });

  it('starts on the offer column a link named', async () => {
    getOptions.mockResolvedValue({
      ...OPTIONS,
      candidates: [
        { column: 'discount', values: ['no', 'yes'], suggested_treated: 'yes' },
        { column: 'got_offer', values: ['0', '1'], suggested_treated: '1' },
      ],
    });
    mount('got_offer');
    await userEvent.click(await screen.findByRole('button', { name: /find who it helps/i }));
    await waitFor(() =>
      expect(runIt).toHaveBeenCalledWith('r1', expect.objectContaining({ treatment: 'got_offer', treated_value: '1' })),
    );
  });

  it('shows the friendly refusal returned by the server', async () => {
    runIt.mockRejectedValue(new Error('refused'));
    mount();
    await userEvent.click(await screen.findByRole('button', { name: /find who it helps/i }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});

describe('targeting CSV', () => {
  it('neutralises cells a spreadsheet would run as formulas', () => {
    expect(csvCell('=HYPERLINK("x")')).toBe(`"'=HYPERLINK(""x"")"`);
    for (const bad of ['+1', '-2+3', '@SUM(A1)', '\tcmd', '\rcmd']) {
      expect(csvCell(bad).startsWith(`"'`)).toBe(true);
    }
    expect(csvCell('plain')).toBe('"plain"');
    expect(csvCell(null)).toBe('""');
    expect(csvCell(-0.05)).toBe('"-0.05"');
    const res = {
      ...RESULT,
      targeting: { ...RESULT.targeting, rows: [{ row: 1, uplift: 0.3, values: { x1: '=1+1' } }] },
    };
    expect(csv(res).split('\n')[1]).toBe(`"1","0.3","'=1+1"`);
  });
});
