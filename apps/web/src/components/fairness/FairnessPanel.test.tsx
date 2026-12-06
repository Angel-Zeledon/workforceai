import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { FairnessPanel } from './FairnessPanel';
import { metricText } from './fairnessFormat';
import type { FairnessAnalysis, FairnessState } from './fairnessTypes';

const getState = vi.fn();
const runIt = vi.fn();

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    trialFairness: (r: string, t: string) => getState(r, t),
    runFairness: (r: string, t: string, b: unknown) => runIt(r, t, b),
  },
}));

const TH = { kind: 'max' as const, ok: 0.1, review: 0.2 };

const ANALYSIS: FairnessAnalysis = {
  task: 'classification',
  target: 'y',
  computed_at: '2026-11-30T10:00:00+00:00',
  rows_scored: 360,
  min_group_rows: 30,
  positive_class: 'yes',
  attributes: [
    {
      column: 'sex',
      grouping: { kind: 'categories' },
      is_model_input: false,
      overall: 'risk',
      groups: [
        { value: 'F', n: 200, small: false, limited: false, positive_rate: 0.3, selection_rate: 0.5, accuracy: 0.75, tpr: 0.75, fpr: 0.25, precision: 0.75 },
        { value: 'M', n: 150, small: false, limited: false, positive_rate: 0.3, selection_rate: 0.275, accuracy: 0.725, tpr: 0.5, fpr: 0.05, precision: 0.9 },
        { value: 'X', n: 10, small: true, limited: false, positive_rate: 0.1, selection_rate: 1, accuracy: 0.5, tpr: null, fpr: null, precision: null },
      ],
      disparities: {
        demographic_parity_difference: { value: 0.225, verdict: 'risk', threshold: TH, highest: 'F', lowest: 'M', groups_compared: 2 },
        demographic_parity_ratio: {
          value: 0.55,
          verdict: 'risk',
          threshold: { kind: 'min', ok: 0.8, review: 0.6 },
          highest: 'F',
          lowest: 'M',
          groups_compared: 2,
          four_fifths_pass: false,
        },
        error_rate_gap: { value: 0.025, verdict: 'ok', threshold: { kind: 'max', ok: 0.05, review: 0.1 }, highest: 'M', lowest: 'F', groups_compared: 2 },
      },
      warnings: [
        { kind: 'small_groups', params: { groups: ['X'], min_rows: 30 } },
        { kind: 'proxies', params: { columns: ['height'] } },
      ],
      proxies: [{ column: 'height', strength: 0.72, level: 'strong', importance: 0.4 }],
      what_if: {
        applied: false,
        accuracy_before: 0.74,
        accuracy_after: 0.7,
        demographic_parity_difference_before: 0.225,
        demographic_parity_difference_after: 0.01,
        groups: [],
      },
      mitigations: [
        { kind: 'remove_proxies', params: { columns: ['height'] } },
        { kind: 'per_group_thresholds', params: { legal_warning: true } },
        { kind: 'human_review', params: {} },
      ],
    },
  ],
};

const STATE: FairnessState = {
  task: 'classification',
  target: 'y',
  analysis: null,
  candidates: [
    { column: 'sex', kind: 'categorical', n_unique: 2, suggested: true, is_age: false },
    { column: 'age', kind: 'numeric', n_unique: 60, suggested: true, is_age: true },
    { column: 'seg', kind: 'categorical', n_unique: 3, suggested: false, is_age: false },
  ],
  min_group_rows: 30,
  max_attributes: 5,
  classes: ['no', 'yes'],
  default_positive_class: 'yes',
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <FairnessPanel runId="r1" trialId="t1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getState.mockResolvedValue(STATE);
  runIt.mockResolvedValue(ANALYSIS);
});

describe('metricText', () => {
  it('shows differences of rates as points and the rest as plain numbers', () => {
    expect(metricText('demographic_parity_difference', 0.225)).toMatch(/22[.,]5 pts/);
    expect(metricText('demographic_parity_ratio', 0.8)).toMatch(/^0[.,]8$/);
  });
});

describe('<FairnessPanel>', () => {
  it('lists the columns, marks sensitive ones and needs a choice before running', async () => {
    mount();
    expect(await screen.findByRole('checkbox', { name: 'sex' })).toBeInTheDocument();
    expect(screen.getAllByText(/looks sensitive/i).length).toBe(2);
    expect(screen.getByText(/banded by age/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /check fairness/i })).toBeDisabled();
    expect(screen.getByText(/nothing checked yet/i)).toBeInTheDocument();
    expect(screen.getByText(/EU AI Act/)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /about/i }).length).toBeGreaterThanOrEqual(2);
  });

  it('sends the chosen attributes and shows verdicts, limits, warnings and hints', async () => {
    mount();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'sex' }));
    await userEvent.click(screen.getByRole('button', { name: /check fairness/i }));
    await waitFor(() => expect(runIt).toHaveBeenCalled());
    expect(runIt).toHaveBeenCalledWith('r1', 't1', {
      columns: [{ column: 'sex' }],
      positive_class: undefined,
    });
    expect(await screen.findByText(/there are large differences between groups/i)).toBeInTheDocument();
    expect(screen.getByText(/does not use this attribute as an input/i)).toBeInTheDocument();
    expect(screen.getByText(/fails the four-fifths rule/i)).toBeInTheDocument();
    expect(screen.getAllByText('Risk').length).toBeGreaterThanOrEqual(3);
    expect(screen.getByText('OK')).toBeInTheDocument();
    expect(screen.getAllByText(/OK up to 10 pts, review up to 20 pts/).length).toBe(1);
    expect(screen.getByText(/too few rows/i, { selector: 'span.pill-neutral' })).toBeInTheDocument();
    expect(screen.getByText(/never compared: no conclusions/i)).toBeInTheDocument();
    expect(screen.getByText('height', { selector: 'code' })).toBeInTheDocument();
    expect(screen.getByText(/nothing was applied/i)).toBeInTheDocument();
    expect(screen.getByText(/can be illegal for decisions about people/i)).toBeInTheDocument();
    expect(screen.getByText(/keep a person reviewing/i)).toBeInTheDocument();
  });

  it('restores the last analysis and its choices', async () => {
    getState.mockResolvedValue({ ...STATE, analysis: ANALYSIS });
    mount();
    expect(await screen.findByText(/checked on .* with 360 test rows/i)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole('checkbox', { name: 'sex' })).toHaveAttribute('aria-checked', 'true'));
    expect(screen.getByRole('button', { name: /check again/i })).toBeEnabled();
  });

  it('shows the error when the check fails', async () => {
    runIt.mockRejectedValue(new Error('boom'));
    mount();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'seg' }));
    await userEvent.click(screen.getByRole('button', { name: /check fairness/i }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});
