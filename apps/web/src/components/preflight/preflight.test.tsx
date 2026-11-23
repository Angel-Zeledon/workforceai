import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { pipelineSpecsApi } from '@/api/endpoints';
import { preflightApi, type PreflightIssue, type PreflightResponse } from '@/api/preflight';
import type { ModelSelection, PipelineSpecStep } from '@/api/types';
import { i18n } from '@/i18n';
import { ModelSuitabilityNote } from './ModelSuitabilityNote';
import { PreflightPanel, type PreflightPanelProps } from './PreflightPanel';
import { applyFix } from './preflightFixes';
import { usePreflightStore } from './preflightStore';
import { TrialWarnings } from './TrialWarnings';

const SELECTION: ModelSelection = {
  mode: 'compare',
  models: [
    { id: 'lr', mode: 'auto', params: {} },
    { id: 'knn', mode: 'manual', params: { n_neighbors: 500 } },
  ],
};
const STEPS: PipelineSpecStep[] = [
  { id: 's1', type: 'standard_scaler', columns: ['a', 'answer'], params: {}, enabled: true },
];

const issue = (over: Partial<PreflightIssue>): PreflightIssue => ({
  code: 'data_few_rows',
  severity: 'warning',
  params: { rows: 20 },
  fixes: [],
  ...over,
});

function response(issues: PreflightIssue[], over: Partial<PreflightResponse> = {}): PreflightResponse {
  return { status: 'ok', rows: 80, issues, suitability: {}, ...over };
}

function mount(over: Partial<PreflightPanelProps> = {}) {
  const props: PreflightPanelProps = {
    specId: 'spec',
    projectId: 'proj',
    dataSourceId: 'ds',
    name: 'Churn',
    datasetId: 'data',
    target: 'y',
    steps: STEPS,
    selection: SELECTION,
    newStepId: () => 'new',
    modelName: (id) => (id === 'knn' ? 'K Neighbors' : id),
    onSteps: vi.fn(),
    onSelection: vi.fn(),
    onGo: vi.fn(),
    onOpenStep: vi.fn(),
    onCreated: vi.fn(),
    ...over,
  };
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PreflightPanel {...props} />
    </QueryClientProvider>,
  );
  return props;
}

beforeEach(() => {
  usePreflightStore.getState().clear();
});
afterEach(async () => {
  vi.restoreAllMocks();
  await i18n.changeLanguage('en');
});

describe('PreflightPanel', () => {
  it('says each problem in words, groups it by severity and tells the Train button', async () => {
    vi.spyOn(preflightApi, 'run').mockResolvedValue(
      response([
        issue({ code: 'data_rows_identical', severity: 'block', params: { rows: 30 } }),
        issue({
          code: 'model_neighbors_exceed_rows',
          severity: 'model',
          model_id: 'knn',
          params: { neighbors: 500, rows: 80 },
        }),
        issue({}),
      ]),
    );
    mount();
    expect(await screen.findByText('1 problem stops training')).toBeInTheDocument();
    expect(screen.getByText(/All 30 rows are identical/)).toBeInTheDocument();
    expect(screen.getByText('K Neighbors:')).toBeInTheDocument();
    expect(screen.getByText(/Only 20 rows/)).toBeInTheDocument();
    await waitFor(() => expect(usePreflightStore.getState().blocks).toBe(1));
  });

  it('speaks Spanish', async () => {
    await i18n.changeLanguage('es');
    vi.spyOn(preflightApi, 'run').mockResolvedValue(
      response([
        issue({ fixes: [{ action: 'drop_columns', params: { columns: ['id'] } }], code: 'data_id_columns', params: { columns: 'id' } }),
      ]),
    );
    mount();
    expect(await screen.findByRole('button', { name: 'Quitar la columna id' })).toBeInTheDocument();
    expect(screen.getByText(/no ayudan a predecir: id/)).toBeInTheDocument();
  });

  it('applies a fix in one click', async () => {
    vi.spyOn(preflightApi, 'run').mockResolvedValue(
      response([
        issue({
          code: 'preflight_folds_reduced_class',
          params: { requested: 10, used: 3, smallest: 5 },
          fixes: [{ action: 'set_folds', params: { fold: 3 } }],
        }),
      ]),
    );
    const props = mount();
    await userEvent.click(await screen.findByRole('button', { name: 'Use 3 folds' }));
    expect(props.onSelection).toHaveBeenCalledWith({ ...SELECTION, validation: { fold: 3 } });
  });

  it('"Choose Regression instead" makes a regression copy of the pipeline', async () => {
    vi.spyOn(preflightApi, 'run').mockResolvedValue(
      response([
        issue({
          code: 'data_target_looks_continuous',
          severity: 'block',
          params: { target: 'y', classes: 70, rows: 80 },
          fixes: [
            { action: 'switch_task', params: { task: 'regression' } },
            { action: 'pick_target', params: {} },
          ],
        }),
      ]),
    );
    const create = vi
      .spyOn(pipelineSpecsApi, 'create')
      .mockResolvedValue({ id: 'spec-2' } as never);
    const props = mount();
    await userEvent.click(await screen.findByRole('button', { name: 'Choose Regression instead' }));
    await waitFor(() => expect(props.onCreated).toHaveBeenCalledWith('spec-2'));
    expect(create.mock.calls[0]![1]).toMatchObject({
      name: 'Churn (Regression)',
      task: 'regression',
      target_column: 'y',
      dataset_id: 'data',
    });
    // An action this build cannot do in one click has no button.
    expect(screen.getAllByRole('button')).toHaveLength(1);
  });

  it('offers no edits to someone who can only look', async () => {
    vi.spyOn(preflightApi, 'run').mockResolvedValue(
      response([issue({ fixes: [{ action: 'set_folds', params: { fold: 3 } }] })]),
    );
    mount({ readOnly: true });
    expect(await screen.findByText(/Only 20 rows/)).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('says when there is nothing wrong, and when the check itself failed', async () => {
    const run = vi.spyOn(preflightApi, 'run').mockResolvedValue(response([]));
    mount();
    expect(await screen.findByText('Checked on 80 rows: no problems found.')).toBeInTheDocument();
    run.mockRejectedValue(new Error('offline'));
    mount({ specId: 'other' });
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeInTheDocument();
  });
});

describe('ModelSuitabilityNote', () => {
  it('explains under the algorithm why it fits badly', () => {
    const { container } = render(<ModelSuitabilityNote modelId="lightgbm" />);
    expect(container).toBeEmptyDOMElement();
    act(() =>
      usePreflightStore.getState().set({
        blocks: 0,
        suitability: {
          lightgbm: [issue({ code: 'model_leaf_needs_more_rows', params: { needed: 40, rows: 25 } })],
        },
      }),
    );
    expect(screen.getByText(/Needs about 40 rows/)).toBeInTheDocument();
  });
});

describe('TrialWarnings', () => {
  it('lists the cautions of a trained model and is silent without any', async () => {
    const { container, rerender } = render(<TrialWarnings params={{}} model="dt" />);
    expect(container).toBeEmptyDOMElement();
    rerender(
      <TrialWarnings
        model="dt"
        params={{ _notes: [{ code: 'result_constant_predictions', params: {} }] }}
      />,
    );
    await userEvent.click(screen.getByText('1 caution'));
    expect(screen.getByText(/predicts the same value for every row/)).toBeVisible();
  });
});

describe('applyFix', () => {
  const ctx = { steps: STEPS, selection: SELECTION, newStepId: () => 'new' };
  const models = (action: string, params: Record<string, unknown>) =>
    applyFix({ action, params }, ctx)?.selection?.models;

  it('drops a column everywhere and adds one drop step', () => {
    expect(applyFix({ action: 'drop_columns', params: { columns: ['answer'] } }, ctx)?.steps).toEqual([
      { ...STEPS[0], columns: ['a'] },
      { id: 'new', type: 'drop_columns', columns: ['answer'], params: {}, enabled: true },
    ]);
    const only = { ...ctx, steps: [{ ...STEPS[0]!, columns: ['answer'] }] };
    expect(applyFix({ action: 'drop_columns', params: { columns: ['answer'] } }, only)?.steps).toHaveLength(1);
  });

  it('changes one algorithm without touching the others', () => {
    expect(models('remove_model', { model_id: 'knn' })?.map((m) => m.id)).toEqual(['lr']);
    expect(models('reset_params', { model_id: 'knn' })?.[1]).toMatchObject({ mode: 'auto', params: {} });
    expect(
      models('set_param', { model_id: 'knn', param: 'n_neighbors', value: 20 })?.[1]?.params,
    ).toEqual({ n_neighbors: 20 });
  });

  it('forecast, dates, groups and rare classes', () => {
    const sel = (action: string, params: Record<string, unknown>) =>
      applyFix({ action, params }, ctx)?.selection;
    expect(sel('set_horizon', { fh: 4 })?.forecast).toEqual({ fh: 4 });
    expect(sel('set_duplicates', { rule: 'sum' })?.forecast).toEqual({ duplicates: 'sum' });
    expect(sel('drop_bad_dates', { rows: 2 })?.forecast).toEqual({ bad_dates: 'drop' });
    expect(sel('set_date_column', { column: 'ds' })?.forecast).toEqual({ date_column: 'ds' });
    expect(sel('drop_rare_classes', {})?.validation).toEqual({ drop_rare_classes: true });
    const grouped = {
      ...ctx,
      selection: {
        ...SELECTION,
        validation: { fold: 5, fold_strategy: 'groupkfold' as const, fold_groups: 'g' },
      },
    };
    expect(applyFix({ action: 'clear_groups', params: {} }, grouped)?.selection?.validation).toEqual({
      fold: 5,
    });
  });

  it('ignores an action from a newer server', () => {
    expect(applyFix({ action: 'teleport', params: {} }, ctx)).toBeNull();
  });
});
