import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DecisionPanel, DecisionUnavailable } from './DecisionPanel';
import { classificationImpact, type ThresholdCounts } from './impactMath';
import { EMPTY_IMPACT, classificationInputs, type ImpactSaved } from './impactState';

const getDecision = vi.fn();
const saveDecision = vi.fn();

vi.mock('@/api/decision', () => ({
  decisionApi: {
    get: (r: string, t: string) => getDecision(r, t),
    save: (r: string, t: string, b: object) => saveDecision(r, t, b),
  },
}));

// 100 holdout rows: 10 real, 90 not. Top 10% acts on 10 rows with 6 real.
const counts: ThresholdCounts = {
  thresholds: [0, 0.5, 1],
  tp: [10, 8, 0],
  fp: [90, 18, 0],
  n_pos: 10,
  n_neg: 90,
  baseline: null,
  rank: { pct: [10], thresholds: [0.7], tp: [6], fp: [4] },
};
const SAVED: ImpactSaved = { ...EMPTY_IMPACT, currency: 'EUR', cases: '1000', value: '100', actCost: '5', missCost: '20' };
const money = (v: number) => `EUR ${Math.round(v)}`;

function mount(saved: ImpactSaved = SAVED) {
  const impact = classificationImpact(counts, classificationInputs(saved))!;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <DecisionPanel runId="r1" trialId="t1" impact={impact} saved={saved} money={money} positive="yes" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getDecision.mockResolvedValue({ saved: false });
  saveDecision.mockResolvedValue({ saved: true, threshold: 0.5, currency: 'EUR', values: {} });
});

describe('<DecisionPanel>', () => {
  it('recommends the best cut-off and says it in plain words', () => {
    mount();
    expect(screen.getByTestId('decision-picked')).toHaveTextContent('0.5');
    expect(screen.getByText(/this is the recommended cut-off/i)).toBeInTheDocument();
    // 8 of the 26 acted on are real
    const words = screen.getByTestId('decision-words');
    expect(words).toHaveTextContent(/of every 100 cases you act on, about 31 really are "yes"/i);
    expect(words).toHaveTextContent(/you reach about 80/i);
    expect(words).toHaveTextContent(/80 right catches, 180 false alarms, 20 missed and 720 correctly left alone/i);
    // profit versus doing nothing and acting on everyone (6300 vs -2000 vs 5000)
    expect(screen.getByText('EUR 6300')).toBeInTheDocument();
    expect(screen.getByText('EUR 8300')).toBeInTheDocument();
    expect(screen.getByText('EUR 1300')).toBeInTheDocument();
    expect(screen.getByRole('img', { name: /net value by decision threshold/i })).toBeInTheDocument();
  });

  it('the what-if slider moves the numbers and can go back', async () => {
    const user = userEvent.setup();
    mount();
    const slider = screen.getByRole('slider', { name: /what if the cut-off/i });
    // steps by threshold: 0, 0.5, 0.7, 1 -> index 2 is 0.7 (top 10%: 6 real of 10 acted on)
    fireEvent.change(slider, { target: { value: '2' } });
    expect(screen.getByTestId('decision-picked')).toHaveTextContent('0.7');
    expect(screen.getByTestId('decision-words')).toHaveTextContent(/about 60 really are/i);
    expect(screen.getByText('EUR 4700')).toBeInTheDocument();
    expect(screen.getByTestId('chart-selected')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /back to the recommended cut-off/i }));
    expect(screen.getByTestId('decision-picked')).toHaveTextContent('0.5');
  });

  it('saves the picked cut-off with the numbers, in the chosen currency', async () => {
    const user = userEvent.setup();
    saveDecision.mockResolvedValue({ saved: true, threshold: 0.7, currency: 'EUR', values: {} });
    mount({ ...SAVED, tnValue: '1', capacity: '500' });
    fireEvent.change(screen.getByRole('slider', { name: /what if the cut-off/i }), { target: { value: '2' } });
    await user.click(screen.getByRole('button', { name: /use this cut-off for this model/i }));
    await waitFor(() => expect(saveDecision).toHaveBeenCalled());
    const [run, trial, body] = saveDecision.mock.calls[0];
    expect([run, trial]).toEqual(['r1', 't1']);
    expect(body).toEqual({
      currency: 'EUR',
      threshold: 0.7,
      values: { cases: 1000, value: 100, act_cost: 5, miss_cost: 20, tn_value: 1, success_pct: 100, capacity: 500 },
    });
    expect(await screen.findByText(/saved: this model answers yes from 0\.7/i)).toBeInTheDocument();
  });

  it('explains when the capacity sets the cut-off', () => {
    mount({ ...SAVED, capacity: '100' });
    expect(screen.getByTestId('decision-picked')).toHaveTextContent('0.7');
    expect(screen.getByRole('note')).toHaveTextContent(/limit of 100 cases per month is what sets this cut-off/i);
    expect(screen.getByText(/more than your capacity/i)).toBeInTheDocument();
  });

  it('switches the chart to the share of cases acted on', async () => {
    const user = userEvent.setup();
    mount();
    await user.click(screen.getByRole('radio', { name: /top % acted on/i }));
    expect(screen.getByRole('img', { name: /net value by share of cases acted on/i })).toBeInTheDocument();
  });

  it('shows what is already saved for the model', async () => {
    getDecision.mockResolvedValue({ saved: true, threshold: 0.7, currency: 'EUR', values: {} });
    mount();
    expect(await screen.findByText(/saved before: yes from 0\.7/i)).toBeInTheDocument();
  });
});

describe('<DecisionUnavailable>', () => {
  it('says the optimizer is for yes/no models for now', () => {
    render(<DecisionUnavailable />);
    expect(screen.getByTestId('decision-unavailable')).toHaveTextContent(/for yes\/no models for now/i);
  });
});
