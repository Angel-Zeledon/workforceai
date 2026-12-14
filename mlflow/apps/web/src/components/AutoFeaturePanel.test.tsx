import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AutoFeaturePanel } from './AutoFeaturePanel';
import type { AutoFeJob, AutoFeResult, PipelineSpecStep } from '@/api/types';

const limits = vi.fn();
const list = vi.fn();
const start = vi.fn();
const get = vi.fn();
const cancel = vi.fn();
const keep = vi.fn();

vi.mock('@/api/endpoints', () => ({
  autofeApi: {
    limits: () => limits(),
    list: (p: string) => list(p),
    start: (p: string, b: unknown) => start(p, b),
    get: (id: string) => get(id),
    cancel: (id: string) => cancel(id),
    keep: (id: string, ids: string[], steps: unknown) => keep(id, ids, steps),
  },
}));

const STEPS: PipelineSpecStep[] = [];

function candidate(
  id: string,
  kind: string,
  status: 'helps' | 'neutral' | 'hurts' | 'skipped',
  gain: number | null,
  onnx = true,
) {
  return {
    candidate: {
      id,
      kind,
      title: kind,
      columns: ['a', 'b'],
      steps: [],
      new_columns: [id.replace(':', '_')],
      onnx_supported: onnx,
      onnx_reason: onnx ? null : 'no',
      params: { a: 'income', b: 'debt', column: 'when', by: 'region', values: 'income' },
    },
    status,
    gain,
    score: gain === null ? null : 0.8 + gain,
    fold_gains: gain === null ? [] : [gain, gain, gain],
    better_folds: gain && gain > 0 ? 3 : 0,
    explanation_code: status === 'helps' ? 'gain_helps' : status === 'skipped' ? 'skipped_budget' : 'gain_neutral',
    explanation: 'english fallback',
    error: null,
  };
}

const RESULT: AutoFeResult = {
  task: 'classification',
  metric: 'roc_auc',
  baseline_score: 0.8,
  baseline_std: 0.01,
  candidates: [
    candidate('ratio:income_debt', 'ratio', 'helps', 0.031),
    candidate('days_since:when', 'days_since', 'helps', 0.012, false),
    candidate('difference:income_debt', 'difference', 'neutral', 0.0004),
    candidate('missing_flag:age', 'missing_flag', 'skipped', null),
  ],
  combined_ids: ['ratio:income_debt', 'days_since:when'],
  combined_gain: 0.04,
  rows_used: 300,
  rows_total: 5000,
  elapsed_seconds: 4,
  stopped_early: true,
  notes: [],
  feature_columns: ['income', 'debt'],
};

function job(over: Partial<AutoFeJob> = {}): AutoFeJob {
  return {
    id: 'job-1',
    project_id: 'p1',
    data_source_id: 'ds1',
    target: 'y',
    task: 'classification',
    status: 'succeeded',
    progress: { done: 6, total: 6, phase: 'done' },
    limits: null,
    error: null,
    created_at: null,
    started_at: null,
    finished_at: null,
    result: RESULT,
    ...over,
  };
}

function setup(props: Partial<React.ComponentProps<typeof AutoFeaturePanel>> = {}) {
  const onKeep = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <AutoFeaturePanel
        projectId="p1"
        dataSourceId="ds1"
        target="y"
        task="classification"
        steps={STEPS}
        onKeep={onKeep}
        {...props}
      />
    </QueryClientProvider>,
  );
  return { onKeep };
}

async function openPanel() {
  await userEvent.click(screen.getByRole('button', { name: /suggest new columns/i }));
}

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  limits.mockResolvedValue({
    limits: {
      sample_rows: 20000,
      max_sample_rows: 100000,
      max_candidates: 30,
      max_candidates_hard: 60,
      time_budget_seconds: 120,
      max_time_budget_seconds: 600,
      max_cells: 4000000,
      max_columns: 200,
      min_rows: 100,
    },
    kinds: [],
    tasks: ['classification', 'regression'],
  });
  list.mockResolvedValue([]);
});

describe('AutoFeaturePanel', () => {
  it('explains why each kind of column can help, for the newer kinds too', async () => {
    const more: AutoFeResult = {
      ...RESULT,
      candidates: [
        candidate('log_scale:income', 'log_scale', 'helps', 0.02),
        candidate('binning:income', 'binning', 'neutral', 0.0),
        candidate('target_encoding:city', 'target_encoding', 'helps', 0.05),
        candidate('product:income_debt', 'product', 'neutral', 0.001),
      ],
      combined_ids: [],
      combined_gain: null,
    };
    list.mockResolvedValue([job({ result: more })]);
    get.mockResolvedValue(job({ result: more }));
    setup();
    await openPanel();
    expect(await screen.findByText(/other rows only so it cannot leak/i)).toBeInTheDocument();
    expect(screen.getByText(/a long tail of very large values/i)).toBeInTheDocument();
    expect(screen.getByText(/steps capture thresholds/i)).toBeInTheDocument();
    expect(screen.getByText(/the effect of one depends on the other/i)).toBeInTheDocument();
    expect(screen.getByText(/log and square root of when/i)).toBeInTheDocument();
  });

  it('starts a search with the pipeline as it is and shows progress', async () => {
    start.mockResolvedValue(
      job({ status: 'running', result: null, progress: { done: 2, total: 8, phase: 'candidates' } }),
    );
    get.mockResolvedValue(
      job({ status: 'running', result: null, progress: { done: 2, total: 8, phase: 'candidates' } }),
    );
    setup();
    await openPanel();
    await userEvent.click(screen.getByRole('button', { name: /look for new columns/i }));
    await waitFor(() =>
      expect(start).toHaveBeenCalledWith(
        'p1',
        expect.objectContaining({ data_source_id: 'ds1', target: 'y', task: 'classification', existing_steps: [] }),
      ),
    );
    expect(await screen.findByRole('progressbar')).toHaveAttribute('aria-valuenow', '25');
    expect(screen.getByRole('button', { name: /stop/i })).toBeEnabled();
  });

  it('stops a running search', async () => {
    list.mockResolvedValue([job({ status: 'running', result: null })]);
    get.mockResolvedValue(job({ status: 'running', result: null }));
    cancel.mockResolvedValue(job({ status: 'cancelled', result: null }));
    setup();
    await openPanel();
    await userEvent.click(await screen.findByRole('button', { name: /stop/i }));
    await waitFor(() => expect(cancel).toHaveBeenCalledWith('job-1'));
    expect(await screen.findByText(/search was stopped/i)).toBeInTheDocument();
  });

  it('lists candidates with gains, ticks the helpful ones and keeps them', async () => {
    list.mockResolvedValue([job()]);
    get.mockResolvedValue(job());
    keep.mockResolvedValue({
      steps: [{ id: 'autofe_ratio_x', type: 'numeric_combination', columns: ['a', 'b'], params: {}, enabled: true }],
      candidates: ['ratio:income_debt'],
      new_columns: ['a_div_b'],
      onnx: [],
    });
    const { onKeep } = setup();
    await openPanel();
    expect(await screen.findByText('income divided by debt')).toBeInTheDocument();
    expect(screen.getByText('+0.031')).toBeInTheDocument();
    expect(screen.getByText(/Starting score without new columns: 0.800/)).toBeInTheDocument();
    expect(screen.getByText(/Measured on 300 of 5000 rows/)).toBeInTheDocument();
    const boxes = screen.getAllByRole('checkbox');
    expect(boxes.map((b) => b.getAttribute('aria-checked'))).toEqual(['true', 'true', 'false', 'false']);
    expect(boxes[3]).toBeDisabled(); // not tested: cannot be kept
    expect(screen.getByText(/cannot go into a downloaded ONNX model/i)).toBeInTheDocument();

    await userEvent.click(boxes[1]!); // drop the one ONNX cannot hold
    expect(screen.queryByText(/cannot go into a downloaded ONNX model/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /add 1 to the pipeline/i }));
    await waitFor(() => expect(keep).toHaveBeenCalledWith('job-1', ['ratio:income_debt'], []));
    expect(onKeep).toHaveBeenCalledWith(
      [expect.objectContaining({ id: 'autofe_ratio_x' })],
      ['a_div_b'],
    );
  });

  it('shows the coded error of a failed search in the interface language', async () => {
    list.mockResolvedValue([
      job({
        status: 'failed',
        result: null,
        error: { code: 'autofe_too_few_rows', message: 'x', params: { min_rows: 100, rows: 40 } },
      }),
    ]);
    get.mockResolvedValue(
      job({
        status: 'failed',
        result: null,
        error: { code: 'autofe_too_few_rows', message: 'x', params: { min_rows: 100, rows: 40 } },
      }),
    );
    setup();
    await openPanel();
    expect(await screen.findByRole('alert')).toHaveTextContent(/at least 100 rows/i);
  });

  it('is read only for viewers and demo accounts', async () => {
    list.mockResolvedValue([job()]);
    get.mockResolvedValue(job());
    setup({ readOnly: true });
    await openPanel();
    expect(screen.getByRole('button', { name: /look for new columns|look again/i })).toBeDisabled();
    expect(screen.queryByRole('button', { name: /add .* to the pipeline/i })).not.toBeInTheDocument();
    expect((await screen.findAllByRole('checkbox'))[0]).toBeDisabled();
    expect(screen.getByText(/needs the editor role/i)).toBeInTheDocument();
  });

  it('asks for a target before searching', async () => {
    setup({ target: null });
    await openPanel();
    expect(screen.getByText(/choose the column to predict first/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /look for new columns/i })).toBeDisabled();
  });
});
