import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { WhatIfMeta } from '@/api/whatif';
import { WhatIfPanel } from './WhatIfPanel';

const meta = vi.fn();
const predict = vi.fn();
const sensitivity = vi.fn();
const changes = vi.fn();

vi.mock('@/api/whatif', () => ({
  whatifApi: {
    meta: (...a: unknown[]) => meta(...a),
    predict: (...a: unknown[]) => predict(...a),
    sensitivity: (...a: unknown[]) => sensitivity(...a),
    changes: (...a: unknown[]) => changes(...a),
  },
}));

const META: WhatIfMeta = {
  task: 'classification',
  target: 'approved',
  classes: ['no', 'yes'],
  target_info: {},
  features: [
    { name: 'income', kind: 'number', blocked: null, changeable: true, typical: 50, min: 0, max: 100 },
    { name: 'region', kind: 'choice', blocked: null, changeable: true, typical: 'north', choices: ['north', 'south'] },
    { name: 'age', kind: 'number', blocked: 'protected', changeable: false, typical: 40, min: 18, max: 80, integer: true },
    { name: 'customer_id', kind: 'number', blocked: 'id', changeable: false, typical: 5, min: 0, max: 99, integer: true },
  ],
  samples: [{ values: { income: 30, region: 'south', age: 33, customer_id: 7 }, actual: 'no' }],
  limits: { max_change_features: 3, reasons: 5, points: 40 },
};

const TARGET = { kind: 'trial', runId: 'r1', trialId: 't1' } as const;

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <WhatIfPanel target={TARGET} />
    </QueryClientProvider>,
  );
}

const box = (name: string) => screen.getAllByRole('checkbox').find((b) => b.getAttribute('aria-label') === name)!;

beforeEach(() => {
  vi.clearAllMocks();
  meta.mockResolvedValue(META);
  predict.mockImplementation((_t: unknown, row: { income: number }) =>
    Promise.resolve({
      task: 'classification',
      prediction: row.income >= 60 ? 'yes' : 'no',
      probabilities: row.income >= 60 ? { yes: 0.8, no: 0.2 } : { no: 0.9, yes: 0.1 },
      reasons: [{ feature: 'income', value: row.income, effect: 0.4 }],
      reasons_truncated: false,
      row,
    }),
  );
  sensitivity.mockResolvedValue({
    feature: 'income',
    kind: 'number',
    class: 'no',
    current: 30,
    points: [
      { x: 0, score: 0.99, prediction: 'no' },
      { x: 30, score: 0.9, prediction: 'no' },
      { x: 100, score: 0.1, prediction: 'yes' },
    ],
  });
});

describe('WhatIfPanel', () => {
  it('starts from a real test row and shows the answer, probabilities and reasons', async () => {
    mount();
    expect(await screen.findByTestId('whatif-prediction')).toHaveTextContent('no');
    expect(predict).toHaveBeenCalledWith(TARGET, { income: 30, region: 'south', age: 33, customer_id: 7 });
    expect(screen.getByText('90%')).toBeInTheDocument();
    expect(screen.getAllByTestId('whatif-reason')).toHaveLength(1);
    // Locked columns are labelled, not hidden.
    expect(screen.getAllByText('Protected').length).toBeGreaterThan(0);
    expect(screen.getAllByText('Identifier').length).toBeGreaterThan(0);
  });

  it('asks again, once, after a value stops changing', async () => {
    const user = userEvent.setup();
    mount();
    await screen.findByTestId('whatif-prediction');
    const field = screen.getByRole('spinbutton', { name: /income/i });
    await user.clear(field);
    await user.type(field, '70{Enter}');
    await waitFor(() => expect(screen.getByTestId('whatif-prediction')).toHaveTextContent('yes'), { timeout: 3000 });
    const calls = predict.mock.calls.filter(([, row]) => row.income === 70);
    expect(calls).toHaveLength(1);
  });

  it('says plainly when the model type is not covered', async () => {
    meta.mockRejectedValue({
      response: { status: 422, data: { code: 'whatif_not_available_for_task', params: { task: 'clustering' } } },
    });
    mount();
    expect(await screen.findByText(/does not cover/i)).toBeInTheDocument();
  });

  it('never offers protected or identifier columns as changeable', async () => {
    mount();
    await screen.findByTestId('whatif-prediction');
    expect(box('age')).toBeDisabled();
    expect(box('customer_id')).toBeDisabled();
    expect(box('income')).toBeEnabled();
  });

  it('finds the smallest changes for the marked values and shows the sentence', async () => {
    const user = userEvent.setup();
    changes.mockResolvedValue({
      found: true,
      already: false,
      truncated: false,
      evaluated: 100,
      current_prediction: 'no',
      suggestions: [
        {
          changes: [{ feature: 'income', from: 30, to: 62 }],
          prediction: 'yes',
          cost: 0.4,
          text: { en: 'Change income from 30 to 62. The model then predicts yes.', es: 'Cambia income de 30 a 62.' },
        },
      ],
    });
    mount();
    await screen.findByTestId('whatif-prediction');
    const find = screen.getByRole('button', { name: /find changes/i });
    expect(find).toBeDisabled();
    await user.click(box('income'));
    await user.click(find);
    const list = await screen.findByTestId('whatif-suggestions');
    expect(within(list).getByText(/Change income from 30 to 62/)).toBeInTheDocument();
    expect(changes).toHaveBeenCalledWith(TARGET, expect.objectContaining({ income: 30 }), ['income'], { class: 'yes' });
  });

  it('limits the marked values to three', async () => {
    const user = userEvent.setup();
    const wide: WhatIfMeta = {
      ...META,
      features: ['a', 'b', 'c', 'd'].map((n) => ({
        name: n,
        kind: 'number' as const,
        blocked: null,
        changeable: true,
        typical: 1,
        min: 0,
        max: 2,
      })),
      samples: [],
    };
    meta.mockResolvedValue(wide);
    mount();
    await screen.findByTestId('whatif-prediction');
    for (const n of ['a', 'b', 'c']) await user.click(box(n));
    expect(box('d')).toBeDisabled();
  });

  it('reports a goal that is already met and one that cannot be reached', async () => {
    const user = userEvent.setup();
    changes.mockResolvedValueOnce({ found: false, already: true, truncated: false, evaluated: 0, current_prediction: 'no', suggestions: [] });
    changes.mockResolvedValueOnce({ found: false, already: false, truncated: false, evaluated: 50, current_prediction: 'no', suggestions: [] });
    mount();
    await screen.findByTestId('whatif-prediction');
    await user.click(box('income'));
    await user.click(screen.getByRole('button', { name: /find changes/i }));
    expect(await screen.findByTestId('whatif-already')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /find changes/i }));
    expect(await screen.findByTestId('whatif-none')).toBeInTheDocument();
  });

  it('shows a coded error from the search', async () => {
    const user = userEvent.setup();
    changes.mockRejectedValue({ response: { status: 429, data: { code: 'too_many_requests_try_again_later' } } });
    mount();
    await screen.findByTestId('whatif-prediction', {}, { timeout: 10000 });
    await user.click(box('income'));
    await user.click(screen.getByRole('button', { name: /find changes/i }));
    expect(await screen.findByRole('alert', {}, { timeout: 5000 })).toBeInTheDocument();
  });
});
