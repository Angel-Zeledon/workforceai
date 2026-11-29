/** The "Compare versions" dialog: what it shows for a diff and for missing results. */
import type { ComponentProps } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { PipelineSpecDiff, PipelineSpecRead } from '@/api/types';
import { PipelineVersionDiff } from './PipelineVersionDiff';

const api = vi.hoisted(() => ({ diff: vi.fn() }));
vi.mock('@/api/endpoints', () => ({
  pipelineSpecsApi: { diff: api.diff },
  pipelineStepsApi: {
    catalog: () =>
      Promise.resolve([
        {
          id: 'standard_scaler',
          name: 'Standard scaler',
          category: 'scaling',
          description: '',
          applicable_dtypes: ['numeric'],
          param_schema: [],
          changes_columns: false,
        },
      ]),
  },
  describeApi: { models: () => Promise.resolve([{ id: 'lr', name: 'Logistic Regression' }]) },
}));

const none = { added: 0, removed: 0, changed: 0 };
const spec = (id: string, version: number, label: string | null = null): PipelineSpecRead => ({
  id,
  experiment_id: 'e',
  dataset_id: null,
  data_source_id: null,
  name: 'P',
  family_id: 'f',
  version,
  steps: [],
  model_selection: { mode: 'single' },
  created_at: '2026-11-29T10:00:00Z',
  created_by: 'u',
  label,
});
const VERSIONS = [spec('v1', 1), spec('v2', 2, 'scale age'), spec('v3', 3)];
const side = (id: string, version: number, label: string | null) => ({
  id,
  version,
  name: 'P',
  label,
  restored_from_version: null,
  created_at: '2026-11-29T10:00:00Z',
  created_by: 'u',
  deleted: false,
});

function diffOf(
  over: Partial<PipelineSpecDiff['diff']> = {},
  results: Partial<PipelineSpecDiff['results']> = {},
): PipelineSpecDiff {
  const steps = { added: [], removed: [], changed: [], reordered: false, counts: none };
  return {
    a: side('v2', 2, 'scale age'),
    b: side('v3', 3, null),
    task: 'classification',
    diff: {
      identical: false,
      steps,
      recipes: { added: [], removed: [], changed: [], counts: none },
      models: { added: [], removed: [], changed: [], counts: none, options: [] },
      validation: [],
      forecast: [],
      dataset: null,
      target: null,
      name: null,
      truncated: false,
      ...over,
    },
    results: {
      metric: null,
      greater_is_better: null,
      a: null,
      b: null,
      delta: null,
      improved: null,
      runs_a: 0,
      runs_b: 0,
      ...results,
    },
  };
}

function open(props: Partial<ComponentProps<typeof PipelineVersionDiff>> = {}) {
  const onRestore = vi.fn();
  const onDuplicate = vi.fn();
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <PipelineVersionDiff
          open
          onClose={() => {}}
          versions={VERSIONS}
          currentId="v3"
          task="classification"
          canEdit
          onRestore={onRestore}
          onDuplicate={onDuplicate}
          {...props}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { onRestore, onDuplicate, user: userEvent.setup() };
}

const run = (id: string, value: number) => ({
  run_id: id,
  metric: 'AUC',
  value,
  model: null,
  finished_at: null,
});

beforeEach(() => api.diff.mockReset());

describe('PipelineVersionDiff', () => {
  it('compares the selected version with the previous one and shows the messages', async () => {
    api.diff.mockResolvedValue(diffOf());
    open();
    expect(await screen.findByText('No message')).toBeInTheDocument();
    expect(api.diff).toHaveBeenCalledWith('v2', 'v3');
    expect(screen.getByRole('combobox', { name: 'From' })).toHaveValue('v2');
    expect(screen.getByRole('combobox', { name: 'To' })).toHaveValue('v3');
    // v2's message shows in the commit card (and in the picker option).
    expect(screen.getAllByText(/scale age/).length).toBeGreaterThan(0);
  });

  it('writes steps, columns, parameters and algorithms like a commit diff', async () => {
    api.diff.mockResolvedValue(
      diffOf({
        steps: {
          added: [
            { id: 's2', type: 'standard_scaler', columns: ['age'], params: {}, enabled: true, index: 1 },
          ],
          removed: [],
          changed: [
            {
              id: 's1',
              type: 'standard_scaler',
              index: 2,
              columns: { added: ['fare'], removed: ['id'] },
              params: [{ key: 'with_mean', kind: 'changed', from: true, to: false }],
            },
          ],
          reordered: false,
          counts: { added: 1, removed: 0, changed: 1 },
        },
        models: {
          added: [{ id: 'lr', mode: 'manual', params: { C: 1 }, tuning: { method: 'random' } }],
          removed: [],
          changed: [],
          counts: { added: 1, removed: 0, changed: 0 },
          options: [],
        },
      }),
    );
    open();
    expect(await screen.findByText('with_mean')).toBeInTheDocument();
    expect(document.querySelectorAll('[data-sign="+"]').length).toBeGreaterThanOrEqual(3);
    expect(document.querySelectorAll('[data-sign="-"]').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/true → false/)).toBeInTheDocument();
    expect(await screen.findByText('Logistic Regression')).toBeInTheDocument();
    expect(screen.getByText(/manual settings · tuned \(random\)/)).toBeInTheDocument();
  });

  it('shows the stored results and the delta with links to the runs', async () => {
    api.diff.mockResolvedValue(
      diffOf(
        {},
        {
          metric: 'AUC',
          greater_is_better: true,
          a: run('r1', 0.71),
          b: run('r2', 0.74),
          delta: 0.03,
          improved: true,
          runs_a: 1,
          runs_b: 1,
        },
      ),
    );
    open();
    const box = await screen.findByTestId('version-results');
    expect(within(box).getByText('0.71')).toBeInTheDocument();
    expect(within(box).getByText('0.74')).toBeInTheDocument();
    expect(within(box).getByTestId('version-delta')).toHaveTextContent('+0.03');
    const links = within(box).getAllByRole('link');
    expect(links[0]).toHaveAttribute('href', expect.stringContaining('r1'));
    expect(links[1]).toHaveAttribute('href', expect.stringContaining('r2'));
  });

  it('says when a version has no run instead of inventing a number', async () => {
    api.diff.mockResolvedValue(
      diffOf({}, { metric: 'AUC', greater_is_better: true, b: run('r2', 0.74), runs_a: 0, runs_b: 1 }),
    );
    open();
    const box = await screen.findByTestId('version-results');
    expect(within(box).getByText('v2 has no finished run')).toBeInTheDocument();
    expect(within(box).queryByTestId('version-delta')).toBeNull();
  });

  it('says when neither version has a run', async () => {
    api.diff.mockResolvedValue(diffOf());
    open();
    expect(await screen.findByText(/Neither version has a finished run yet/)).toBeInTheDocument();
  });

  it('says when the versions are the same', async () => {
    api.diff.mockResolvedValue(diffOf({ identical: true }));
    open();
    expect(await screen.findByText('These two versions are the same.')).toBeInTheDocument();
  });

  it('flags a cut list', async () => {
    api.diff.mockResolvedValue(diffOf({ truncated: true, name: { from: 'A', to: 'B' } }));
    open();
    expect(await screen.findByText(/only the first items/)).toBeInTheDocument();
  });

  it('restores or duplicates the version it shows; restore only for an older one', async () => {
    api.diff.mockResolvedValue(diffOf());
    const { onRestore, onDuplicate, user } = open();
    await screen.findByText('No message');
    // "To" is the newest version: nothing to restore.
    expect(screen.queryByRole('button', { name: /Restore v/ })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Duplicate as a new pipeline' }));
    expect(onDuplicate).toHaveBeenCalledWith(expect.objectContaining({ id: 'v3' }));
    await user.selectOptions(screen.getByRole('combobox', { name: 'To' }), 'v2');
    await user.click(screen.getByRole('button', { name: 'Restore v2' }));
    expect(onRestore).toHaveBeenCalledWith(expect.objectContaining({ id: 'v2' }));
  });

  it('hides restore for people who cannot edit', async () => {
    api.diff.mockResolvedValue(diffOf());
    const { user } = open({ canEdit: false });
    await screen.findByText('No message');
    await user.selectOptions(screen.getByRole('combobox', { name: 'To' }), 'v2');
    expect(screen.queryByRole('button', { name: /Restore v/ })).toBeNull();
  });

  it('shows the error of a failed comparison', async () => {
    api.diff.mockRejectedValue(new Error('boom'));
    open();
    await waitFor(() => expect(document.querySelector('p.error')).not.toBeNull());
  });
});
