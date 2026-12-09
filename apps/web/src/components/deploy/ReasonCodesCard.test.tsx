import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { Preview, ReasonCodes } from '@/api/reasonCodes';
import { ReasonCodesCard } from './ReasonCodesCard';

const get = vi.fn();
const save = vi.fn();
const preview = vi.fn();
const suggest = vi.fn();
const check = vi.fn();

vi.mock('@/api/reasonCodes', () => ({
  reasonCodesApi: {
    get: (id: string) => get(id),
    save: (id: string, b: object) => save(id, b),
    preview: (id: string, b: object) => preview(id, b),
    suggest: (id: string) => suggest(id),
    check: (id: string) => check(id),
    notice: vi.fn(),
  },
}));

const BASE: ReasonCodes = {
  saved: true,
  deployment_id: 'd1',
  enabled: true,
  adverse_decision: 'yes',
  top_n: 4,
  method: 'shapley',
  baseline: 'approved',
  language: 'en',
  min_contribution: 0.001,
  dominant_share: 0.7,
  entries: [
    { code: 'R01', features: ['debt_ratio'], allowed: true, text: { en: 'Debt is high', es: 'La deuda es alta' } },
    { code: 'X01', features: ['age'], allowed: false, text: { en: '', es: '' } },
  ],
  table_version: 3,
  features: ['debt_ratio', 'age', 'income'],
  features_error: null,
  importance: {},
  warnings: [
    { kind: 'forbidden_used', codes: ['X01'], features: ['age'] },
    { kind: 'unmapped', codes: [], features: ['income'] },
  ],
  decision_rule: { positive_class: 'yes', threshold: 0.5 },
  last_check: null,
  last_check_at: null,
};

const PREVIEW: Preview = {
  source: 'holdout',
  baseline: { baseline: 'approved', fallback_to_all: false, rows: 60, holdout_rows: 90 },
  positive_class: 'yes',
  threshold: 0.5,
  rows: [
    {
      index: 0,
      values: { debt_ratio: 0.9, age: 30 },
      score: 0.91,
      decision: 'yes',
      adverse: true,
      reasons: [
        { rank: 1, code: 'R01', text: 'Debt is high', text_en: 'Debt is high', text_es: 'La deuda es alta', impact: 0.31, features: ['debt_ratio'] },
      ],
      top_inputs: [{ feature: 'age', value: 30, contribution: 0.2, excluded: 'not_allowed' }],
    },
    { index: 1, values: { debt_ratio: 0.1, age: 50 }, score: 0.1, decision: 'no', adverse: false, reasons: [], top_inputs: [] },
  ],
};

function mount(canWrite = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ReasonCodesCard deploymentId="d1" canWrite={canWrite} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  get.mockResolvedValue(BASE);
  save.mockImplementation((_id: string, b: object) => Promise.resolve({ ...BASE, ...b, table_version: 4 }));
  preview.mockResolvedValue(PREVIEW);
});

describe('<ReasonCodesCard>', () => {
  it('shows the table, the switch and what to review', async () => {
    mount();
    expect(await screen.findByDisplayValue('R01')).toBeInTheDocument();
    expect(screen.getByDisplayValue('debt_ratio')).toBeInTheDocument();
    expect(screen.getByDisplayValue('La deuda es alta')).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: /give reasons for adverse decisions/i })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /R01 may be given as a reason/i })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /X01 may be given as a reason/i })).not.toBeChecked();
    // The model uses a forbidden input, and one input has no code.
    expect(screen.getByText(/not allowed as a reason: age/i)).toBeInTheDocument();
    expect(screen.getByText(/Inputs with no code: income/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^save$/i })).toBeDisabled(); // nothing changed
  });

  it('saves an edited table with trimmed texts', async () => {
    const user = userEvent.setup();
    mount();
    const en = await screen.findByDisplayValue('Debt is high');
    await user.clear(en);
    await user.type(en, '  Debt is too high ');
    expect(screen.getByText(/unsaved changes/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    const body = save.mock.calls[0]![1] as { enabled: boolean; top_n: number; entries: Array<{ code: string; text: { en: string } }> };
    expect(body.enabled).toBe(true);
    expect(body.top_n).toBe(4);
    expect(body.entries[0]).toMatchObject({ code: 'R01', text: { en: 'Debt is too high', es: 'La deuda es alta' } });
    expect(save.mock.calls[0]![0]).toBe('d1');
  });

  it('refuses a table the server would refuse, and says why', async () => {
    const user = userEvent.setup();
    mount();
    const code = await screen.findByDisplayValue('X01');
    await user.clear(code);
    await user.type(code, 'R01');
    expect(screen.getByText(/the code R01 is used twice/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^save$/i })).toBeDisabled();
    expect(save).not.toHaveBeenCalled();
  });

  it('previews sample rows with the reasons and what was left out', async () => {
    const user = userEvent.setup();
    mount();
    await screen.findByDisplayValue('R01');
    await user.click(screen.getByRole('button', { name: /preview on sample rows/i }));
    const section = await screen.findByRole('region', { name: /^preview$/i });
    expect(within(section).getByText('Debt is high')).toBeInTheDocument();
    expect(within(section).getByText(/age: pushed toward the decision, not allowed as a reason/i)).toBeInTheDocument();
    expect(within(section).getByText(/Compared with 60 approved cases/i)).toBeInTheDocument();
    const sent = preview.mock.calls[0]![1] as { entries: unknown[]; sample: number };
    expect(sent.sample).toBe(8);
    expect(sent.entries).toHaveLength(2);
  });

  it('is read-only for people who cannot write', async () => {
    mount(false);
    expect(await screen.findByDisplayValue('R01')).toBeDisabled();
    expect(screen.getByRole('switch', { name: /give reasons/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /add a code/i })).toBeDisabled();
  });

  it('asks for the yes/no decision first when there is none', async () => {
    get.mockResolvedValue({ ...BASE, saved: false, enabled: false, decision_rule: null });
    mount();
    expect(await screen.findByText(/turn on the yes\/no decision of this deployment first/i)).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: /give reasons/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /preview on sample rows/i })).toBeDisabled();
  });
});
