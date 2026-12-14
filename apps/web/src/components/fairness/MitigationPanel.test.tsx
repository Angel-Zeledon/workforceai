import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { MitigationPanel } from './MitigationPanel';
import { AGE_BINS, groupRows, parseBins, targetGap } from './mitigation.helpers';

const side = (sel: number, gap: number) => ({
  rows: 100,
  accuracy: 0.8,
  selection_rate: sel,
  groups: [
    { group: 'F', n: 50, selection_rate: sel - gap / 2, tpr: 0.7, fpr: 0.1, accuracy: 0.8 },
    { group: 'M', n: 50, selection_rate: sel + gap / 2, tpr: 0.8, fpr: 0.1, accuracy: 0.8 },
  ],
  selection_gap: gap,
  tpr_gap: 0.1,
  fpr_gap: 0,
});
const result = {
  id: 'm1',
  method: 'reweighing' as const,
  column: 'sex',
  criterion: null,
  before: side(0.4, 0.3),
  after: side(0.4, 0.05),
  warnings: ['mitigation_small_holdout'],
  improved: true,
  new_trial_id: 't2',
};
const options = {
  supported: true,
  methods: ['reweighing', 'threshold_optimizer'],
  criteria: ['demographic_parity', 'equal_opportunity'],
  classes: ['no', 'yes'],
  default_positive_class: 'yes',
  candidates: [
    { column: 'age', kind: 'numeric' as const, n_unique: 60, suggested: false, is_age: true },
    { column: 'sex', kind: 'categorical' as const, n_unique: 2, suggested: true, is_age: false },
  ],
  items: [{ id: 'm0', method: 'reweighing', criterion: null, column: 'sex', new_trial_id: null, improved: false, created_at: '2026-12-01T10:00:00Z' }],
  is_mitigated: false,
};

const mitigate = vi.fn(async (..._a: unknown[]) => result);
const mitigations = vi.fn(async () => options);
const mitigation = vi.fn(async (_id: string) => ({ ...result, id: 'm0', new_trial_id: null }));
vi.mock('@/api/modelBreadth', () => ({
  modelBreadthApi: {
    mitigations: () => mitigations(),
    mitigate: (...a: unknown[]) => mitigate(...a),
    mitigation: (id: string) => mitigation(id),
  },
}));

function setup() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <MitigationPanel runId="r1" trialId="t1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('MitigationPanel', () => {
  beforeEach(() => {
    mitigate.mockClear();
    mitigation.mockClear();
  });

  it('offers the columns of the model, suggests the sensitive one and applies reweighing', async () => {
    setup();
    const column = (await screen.findByLabelText('Group column')) as HTMLSelectElement;
    expect(column.value).toBe('sex');
    await userEvent.click(screen.getByRole('button', { name: /^apply/i }));
    await waitFor(() => expect(screen.getByTestId('mitigation-result')).toBeTruthy());
    expect(mitigate).toHaveBeenCalledWith('r1', 't1', expect.objectContaining({ method: 'reweighing', column: 'sex' }));
    expect(screen.getByText('30%')).toBeTruthy();
    expect(screen.getByText('5%')).toBeTruthy();
    expect(screen.getByRole('link', { name: /open the new model/i }).getAttribute('href')).toBe('/runs/r1/trials/t2');
  });

  it('prefills cut points for an age column and sends them', async () => {
    setup();
    const column = await screen.findByLabelText('Group column');
    await userEvent.selectOptions(column, 'age');
    const bins = (await screen.findByLabelText('Cut points')) as HTMLInputElement;
    expect(bins.value).toBe(AGE_BINS);
    await userEvent.click(screen.getByRole('button', { name: /^apply/i }));
    await waitFor(() => expect(mitigate).toHaveBeenCalled());
    expect(mitigate).toHaveBeenCalledWith('r1', 't1', expect.objectContaining({ column: 'age', bins: [18, 25, 40, 60] }));
  });

  it('opens an earlier attempt with its numbers instead of crashing on the short list entry', async () => {
    setup();
    await userEvent.click(await screen.findByRole('button', { name: /^view/i }));
    await waitFor(() => expect(mitigation).toHaveBeenCalledWith('m0'));
    expect(await screen.findByTestId('mitigation-result')).toBeTruthy();
  });

  it('says so when the model is not a yes/no classifier', async () => {
    mitigations.mockResolvedValueOnce({ ...options, supported: false, candidates: [] });
    setup();
    expect(await screen.findByText(/yes\/no/i)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /^apply/i })).toBeNull();
  });
});

describe('mitigation helpers', () => {
  it('parses cut points', () => {
    expect(parseBins('')).toBeNull();
    expect(parseBins('40, 18; 25 25')).toEqual([18, 25, 40]);
    expect(parseBins('a, 3')).toBe('invalid');
    expect(parseBins(Array.from({ length: 12 }, (_, i) => i).join(','))).toBe('invalid');
  });
  it('lines up groups and picks the gap of the goal', () => {
    const rows = groupRows(result);
    expect(rows.map((r) => r.group)).toEqual(['F', 'M']);
    expect(targetGap({ ...result, criterion: 'equal_opportunity' }).key).toBe('tpr_gap');
    expect(targetGap(result)).toMatchObject({ key: 'selection_gap', before: 0.3, after: 0.05 });
  });
});
