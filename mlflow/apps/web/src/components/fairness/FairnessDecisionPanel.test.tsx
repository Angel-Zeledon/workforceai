import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { FairnessDecisionPanel } from './FairnessDecisionPanel';
import type { DecisionGroup, DecisionResult, DecisionState } from './fairnessDecisionTypes';

const getState = vi.fn();
const runIt = vi.fn();
const listSources = vi.fn();
const listDeployments = vi.fn();
const getMonitor = vi.fn();
const putMonitor = vi.fn();
const checkNow = vi.fn();
const previewGroups = vi.fn();

vi.mock('@/api/endpoints', () => ({
  runsApi: {
    trialFairnessDecision: (r: string, t: string) => getState(r, t),
    runFairnessDecision: (r: string, t: string, b: unknown) => runIt(r, t, b),
    previewFairnessGroups: (r: string, t: string, b: unknown) => previewGroups(r, t, b),
  },
  dataSourcesApi: { list: (w: string) => listSources(w) },
  deploymentsApi: { list: (w: string) => listDeployments(w) },
  fairnessMonitorApi: {
    get: (d: string) => getMonitor(d),
    put: (d: string, b: unknown) => putMonitor(d, b),
    check: (d: string) => checkNow(d),
  },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: true, isAdmin: true }),
}));

function group(over: Partial<DecisionGroup>): DecisionGroup {
  return {
    value: 'F',
    n: 200,
    small: false,
    limited: false,
    approved: 120,
    approval_rate: 0.6,
    approval_ci: [0.53, 0.67],
    air: null,
    air_ci: null,
    approval_difference: null,
    four_fifths_point: null,
    status: 'reference',
    labelled: null,
    ...over,
  };
}

const RESULT: DecisionResult = {
  schema: 'mymlflow.fairness.decision',
  computed_at: '2026-12-09T10:00:00+00:00',
  source: 'holdout',
  positive_class: 'yes',
  favourable: 'yes',
  cutoff: { source: 'deployment_rule', threshold: 0.35 },
  rows_scored: 360,
  min_group_rows: 30,
  test_only: { matched_rows: 360, match_rate: 1, columns: ['sex'] },
  status: 'flag',
  flags: [
    { attribute: 'sex', measure: 'adverse_impact_ratio', group: 'M', value: 0.67, ci_low: 0.5, ci_high: 0.89, status: 'flag' },
  ],
  attributes: [
    {
      column: 'sex',
      kind: 'test_only',
      reference_group: 'F',
      groups: [
        group({}),
        group({ value: 'M', n: 160, approved: 64, approval_rate: 0.4, approval_ci: [0.33, 0.48], air: 0.67, air_ci: [0.5, 0.89], status: 'flag' }),
        group({ value: 'X', n: 12, small: true, approved: 5, approval_rate: 0.42, approval_ci: [0.2, 0.7], status: 'insufficient' }),
      ],
      summary: { status: 'flag', groups_compared: 2, min_air: 0.67, min_air_group: 'M', flags: [] },
    },
  ],
  warnings: [{ kind: 'small_groups', params: { attribute: 'sex', groups: ['X'] } }],
  mitigations: [{ kind: 'review_cutoff', params: {} }, { kind: 'human_review', params: {} }],
};

const STATE: DecisionState = {
  task: 'classification',
  target: 'y',
  classes: ['no', 'yes'],
  default_positive_class: 'yes',
  candidates: [
    { column: 'seg', kind: 'categorical', n_unique: 3, suggested: false, is_age: false },
    { column: 'age', kind: 'numeric', n_unique: 60, suggested: true, is_age: true },
  ],
  analysis: null,
  cutoff: { source: 'deployment_rule', threshold: 0.35 },
  max_attributes: 5,
};

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <FairnessDecisionPanel runId="r1" trialId="t1" workspaceId="ws1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  getState.mockResolvedValue(STATE);
  runIt.mockResolvedValue(RESULT);
  listSources.mockResolvedValue([{ id: 'ds1', name: 'Protected attributes' }]);
  listDeployments.mockResolvedValue([]);
});

describe('<FairnessDecisionPanel>', () => {
  it('shows the cut-off in force and needs a choice before running', async () => {
    mount();
    expect(await screen.findByText(/0[.,]35 \(deployment rule\)/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /check fairness at the decision/i })).toBeDisabled();
    expect(screen.getByText(/screening evidence, not a legal determination/i)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /about/i }).length).toBeGreaterThanOrEqual(2);
  });

  it('sends the favourable answer, the cut-off and the test-only file joined by id', async () => {
    mount();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'seg' }));
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Favourable answer' }), 'no');
    await userEvent.type(screen.getByRole('textbox', { name: 'Cut-off (optional)' }), '0.4');
    await screen.findByRole('option', { name: 'Protected attributes' });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Data source' }), 'ds1');
    await userEvent.type(screen.getByRole('textbox', { name: 'Id column in that file' }), 'cid');
    await userEvent.type(screen.getByRole('textbox', { name: /Columns to take/ }), 'sex, age');
    await userEvent.click(screen.getByRole('button', { name: /check fairness at the decision/i }));
    await waitFor(() => expect(runIt).toHaveBeenCalled());
    expect(runIt).toHaveBeenCalledWith('r1', 't1', {
      columns: [{ column: 'seg' }, { column: 'sex' }, { column: 'age' }],
      favourable: 'no',
      positive_class: 'yes',
      test_only: { data_source_id: 'ds1', id_column: 'cid', columns: ['sex', 'age'] },
      threshold: 0.4,
    });
  });

  it('shows flags, intervals, small groups, advice and says nothing was applied', async () => {
    getState.mockResolvedValue({ ...STATE, analysis: RESULT });
    mount();
    expect(await screen.findByText(/impact ratio 0[.,]67, below 0[.,]80/i)).toBeInTheDocument();
    expect(screen.getByText(/60(\.0)?\s?% \(53(\.0)?\s?% - 67(\.0)?\s?%\)/)).toBeInTheDocument();
    expect(screen.getByText('Too few rows')).toBeInTheDocument();
    expect(screen.getByText('separate file')).toBeInTheDocument();
    expect(screen.getByText(/never compared: X/i)).toBeInTheDocument();
    expect(screen.getByText(/360 of 360 rows matched an id/i)).toBeInTheDocument();
    expect(screen.getByText(/review the cut-off with your risk team/i)).toBeInTheDocument();
    expect(screen.getByText(/nothing was changed or applied/i)).toBeInTheDocument();
  });

  it('shows the error when the check fails', async () => {
    runIt.mockRejectedValue(new Error('boom'));
    mount();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'seg' }));
    await userEvent.click(screen.getByRole('button', { name: /check fairness at the decision/i }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});

describe('<FairnessMonitorCard> inside the panel', () => {
  it('says so when no deployment serves the model', async () => {
    mount();
    expect(await screen.findByText(/no active deployment serves this model/i)).toBeInTheDocument();
  });

  it('saves the monitor with the panel choices and checks now', async () => {
    listDeployments.mockResolvedValue([{ id: 'dep1', trial_id: 't1', status: 'active' }]);
    getMonitor.mockResolvedValue({
      deployment_id: 'dep1',
      enabled: false,
      interval_seconds: null,
      has_decision_rule: true,
      last_run_at: null,
      last_status: null,
      last_error: null,
      latest_check: null,
    });
    putMonitor.mockResolvedValue({
      deployment_id: 'dep1',
      enabled: true,
      interval_seconds: 86400,
      has_decision_rule: true,
      last_run_at: null,
      last_status: null,
      last_error: null,
      latest_check: null,
    });
    checkNow.mockResolvedValue({ id: 'c1', status: 'ok', rows_scored: 100, flags: [], new_flags: [], created_at: null, source: 'manual' });
    mount();
    expect(await screen.findByText(/no check yet/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /save monitor/i })).toBeDisabled();
    await screen.findByRole('option', { name: 'Protected attributes' });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Data source' }), 'ds1');
    await userEvent.type(screen.getByRole('textbox', { name: 'Id column in that file' }), 'cid');
    await userEvent.type(screen.getByRole('textbox', { name: /Columns to take/ }), 'sex');
    await userEvent.click(screen.getByRole('button', { name: /save monitor/i }));
    await waitFor(() => expect(putMonitor).toHaveBeenCalled());
    expect(putMonitor).toHaveBeenCalledWith('dep1', {
      columns: [{ column: 'sex' }],
      test_only: { data_source_id: 'ds1', id_column: 'cid', columns: ['sex'] },
      favourable: 'yes',
      enabled: true,
      interval_seconds: 86400,
    });
    const now = await screen.findByRole('button', { name: /check now/i });
    await waitFor(() => expect(now).toBeEnabled());
    await userEvent.click(now);
    await waitFor(() => expect(checkNow).toHaveBeenCalledWith('dep1'));
  });
});

describe('<CustomGroupsEditor> inside the panel', () => {
  async function defineYoungNorth() {
    await userEvent.click(await screen.findByRole('button', { name: /define your own groups/i }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Name of this grouping' }), 'young north');
    await userEvent.type(screen.getByRole('textbox', { name: 'Group name' }), 'young north');
    const cols = screen.getAllByRole('combobox', { name: 'Column' });
    const vals = screen.getAllByRole('textbox', { name: 'Value' });
    await userEvent.type(cols[0], 'age');
    await userEvent.selectOptions(screen.getAllByRole('combobox', { name: 'Operator' })[0], 'lt');
    await userEvent.type(vals[0], '26');
    await userEvent.click(screen.getByRole('button', { name: 'Add a rule' }));
    await userEvent.type(screen.getAllByRole('combobox', { name: 'Column' })[1], 'region');
    await userEvent.type(screen.getAllByRole('textbox', { name: 'Value' })[1], 'North');
  }

  it('previews group sizes from the rules and flags small groups', async () => {
    previewGroups.mockResolvedValue({
      min_group_rows: 30,
      attributes: [{ name: 'young north', rows: 300, groups: [{ label: 'young north', n: 12, small: true }, { label: '(other)', n: 288, small: false }] }],
    });
    mount();
    await defineYoungNorth();
    await userEvent.click(screen.getByRole('button', { name: 'Preview group sizes' }));
    await waitFor(() => expect(previewGroups).toHaveBeenCalled());
    expect(previewGroups.mock.calls[0][2]).toEqual({
      custom_groups: [{ name: 'young north', groups: [{ label: 'young north', all: [
        { column: 'age', op: 'lt', value: 26 }, { column: 'region', op: 'eq', value: 'North' }] }] }],
    });
    expect(await screen.findByText('under 30 rows')).toBeInTheDocument();
    expect(screen.getByText('(other)')).toBeInTheDocument();
  });

  it('sends the custom groups with the run, and the button needs no other column', async () => {
    mount();
    expect(await screen.findByRole('button', { name: /check fairness at the decision/i })).toBeDisabled();
    await defineYoungNorth();
    const run = screen.getByRole('button', { name: /check fairness at the decision/i });
    await waitFor(() => expect(run).toBeEnabled());
    await userEvent.click(run);
    await waitFor(() => expect(runIt).toHaveBeenCalled());
    const body = runIt.mock.calls[0][2];
    expect(body.columns).toEqual([]);
    expect(body.custom_groups[0].groups[0].all[1]).toEqual({ column: 'region', op: 'eq', value: 'North' });
  });

  it('parses a list for "is one of" and ignores incomplete rules', async () => {
    mount();
    await userEvent.click(await screen.findByRole('button', { name: /define your own groups/i }));
    await userEvent.type(screen.getByRole('textbox', { name: 'Name of this grouping' }), 'g');
    await userEvent.type(screen.getByRole('textbox', { name: 'Group name' }), 'core');
    await userEvent.type(screen.getByRole('combobox', { name: 'Column' }), 'region');
    await userEvent.selectOptions(screen.getByRole('combobox', { name: 'Operator' }), 'in');
    expect(screen.getByRole('button', { name: 'Preview group sizes' })).toBeDisabled();
    await userEvent.type(screen.getByRole('textbox', { name: 'Value' }), 'N, S');
    await userEvent.click(screen.getByRole('button', { name: 'Preview group sizes' }));
    await waitFor(() => expect(previewGroups).toHaveBeenCalled());
    expect(previewGroups.mock.calls[0][2].custom_groups[0].groups[0].all[0]).toEqual({ column: 'region', op: 'in', value: ['N', 'S'] });
  });
});
