import { beforeEach, describe, expect, it, vi } from 'vitest';
import { configure, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { NewExperiment } from './NewExperiment';

// The first render of this page is slow on a cold transform cache.
configure({ asyncUtilTimeout: 10_000 });

const profileMock = vi.fn();
const mocks = vi.hoisted(() => ({
  create: vi.fn(),
  remove: vi.fn(),
  submit: vi.fn(),
  access: vi.fn(),
  setupParams: vi.fn(),
  sources: vi.fn(),
  templates: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'WS' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'p-1', name: 'Proj' }) },
  dataSourcesApi: {
    list: () => mocks.sources(),
    profile: (id: string, n: number, targetColumn?: string) => profileMock(id, n, targetColumn),
  },
  templatesApi: { list: () => mocks.templates() },
  describeApi: { setupParams: () => mocks.setupParams() },
  experimentsApi: { create: mocks.create, remove: mocks.remove },
  runsApi: { submit: mocks.submit },
  projectMembersApi: { access: mocks.access },
}));
vi.mock('@/components/ColumnPickerModal', () => ({ ColumnPickerModal: () => null }));
vi.mock('@/components/ExperimentConfigForm', () => ({ ExperimentConfigForm: () => null }));
vi.mock('@/components/ExperimentDesignerModal', () => ({ ExperimentDesignerModal: () => null }));

type Suggestion = { task: string | null; target: string | null; reason: string };
const suggest = (s: Suggestion) => ({ suggested_task: s });

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/projects/p-1/experiments/new']}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/experiments/new" element={<NewExperiment />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const pill = (name: RegExp) => screen.getByRole('button', { name });

const CSV = { id: 'ds-1', name: 'churn.csv', kind: 'csv_upload', config: { rows: 100, columns: ['age', 'churn'] } };

beforeEach(() => {
  Object.values(mocks).forEach((m) => m.mockReset());
  mocks.sources.mockResolvedValue([CSV]);
  mocks.templates.mockResolvedValue({ items: [] });
  mocks.setupParams.mockReturnValue(new Promise(() => {}));
  mocks.access.mockResolvedValue({ can_edit: true, can_manage: false });
});

describe('NewExperiment task suggestion', () => {
  beforeEach(() => {
  profileMock.mockReset();
});
  it('says so when changing the task drops the options a template filled in', async () => {
    mocks.templates.mockResolvedValue({
      items: [{ id: 't1', name: 'Baseline', setup_params: { fold: 3 } }],
    });
    renderPage();
    await userEvent.selectOptions(await screen.findByLabelText(/^Start from template/), 't1');
    expect(screen.queryByTestId('options-dropped')).not.toBeInTheDocument();
    await userEvent.click(pill(/Regression/));
    expect(await screen.findByTestId('options-dropped')).toHaveTextContent(/were reset/);
  });

  it('pre-selects the suggested task when the suggestion has a target', async () => {
    profileMock.mockResolvedValue(
      suggest({ task: 'regression', target: 'price', reason: 'price is continuous.' }),
    );
    renderPage();
    await waitFor(() => expect(pill(/^Regression/)).toHaveAttribute('aria-pressed', 'true'), {
      timeout: 15_000,
    });
    expect(screen.getByTestId('task-suggestion')).toHaveTextContent('price is continuous.');
  });

  it('pre-selects nothing when no target is known, but shows the reason', async () => {
    profileMock.mockResolvedValue(
      suggest({ task: 'clustering', target: null, reason: 'No target column is recorded.' }),
    );
    renderPage();
    await waitFor(
      () => expect(screen.getByTestId('task-suggestion')).toHaveTextContent('No target column is recorded.'),
      { timeout: 15_000 },
    );
    expect(pill(/^Classification/)).toHaveAttribute('aria-pressed', 'true');
    expect(pill(/^Clustering/)).toHaveAttribute('aria-pressed', 'false');
  });

  it('pre-selects nothing when the task is null', async () => {
    profileMock.mockResolvedValue(
      suggest({ task: null, target: 'churn', reason: 'churn holds a single value.' }),
    );
    renderPage();
    await waitFor(() =>
      expect(screen.getByTestId('task-suggestion')).toHaveTextContent('No task suggested'),
    );
    expect(pill(/^Classification/)).toHaveAttribute('aria-pressed', 'true');
  });

  it('does not overwrite an explicit task choice when the profile arrives late', async () => {
    let resolve: (v: unknown) => void = () => {};
    profileMock.mockReturnValue(new Promise((r) => (resolve = r)));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: /^Clustering/ }));
    resolve(suggest({ task: 'regression', target: 'price', reason: 'price is continuous.' }));
    await waitFor(() => expect(screen.getByTestId('task-suggestion')).toBeInTheDocument());
    expect(pill(/^Clustering/)).toHaveAttribute('aria-pressed', 'true');
    expect(pill(/^Regression/)).toHaveAttribute('aria-pressed', 'false');
  });

  it('re-requests the profile with target_column when the user picks a target', async () => {
    profileMock.mockImplementation((_id: string, _n: number, target?: string) =>
      Promise.resolve(
        target
          ? suggest({ task: 'regression', target, reason: `${target} is continuous.` })
          : suggest({ task: 'clustering', target: null, reason: 'No target column is recorded.' }),
      ),
    );
    renderPage();
    const select = await screen.findByLabelText(/^Target column/);
    await waitFor(() => expect(profileMock).toHaveBeenCalledWith('ds-1', 25, undefined));
    await userEvent.selectOptions(select, 'age');
    await waitFor(() => expect(profileMock).toHaveBeenCalledWith('ds-1', 25, 'age'));
    await waitFor(() => expect(pill(/^Regression/)).toHaveAttribute('aria-pressed', 'true'));
  });
});

describe('NewExperiment launch', () => {
  const SCHEMA = { task: 'classification', groups: [], parameters: [] };
  const launch = () => screen.getByRole('button', { name: /Create & run experiment/ });

  async function fillAndWait() {
    profileMock.mockResolvedValue(suggest({ task: null, target: null, reason: 'x' }));
    mocks.setupParams.mockResolvedValue(SCHEMA);
    renderPage();
    await userEvent.type(await screen.findByLabelText(/^Experiment name/), 'Churn');
    await waitFor(() => expect(launch()).toBeEnabled());
  }

  it('lists everything still missing under the button', async () => {
    mocks.setupParams.mockResolvedValue(SCHEMA);
    renderPage();
    await screen.findByLabelText(/^Experiment name/);
    expect(await screen.findByText('Missing: a name.')).toBeInTheDocument();
    expect(launch()).toBeDisabled();
  });

  it('retries only the run after a failed submit, without creating a second experiment', async () => {
    await fillAndWait();
    mocks.create.mockResolvedValue({ id: 'exp-1' });
    mocks.submit.mockRejectedValueOnce(new Error('plan limit'));
    mocks.submit.mockResolvedValue({ id: 'run-1' });
    await userEvent.click(launch());
    await waitFor(() => expect(mocks.submit).toHaveBeenCalledTimes(1));
    await userEvent.click(await screen.findByRole('button', { name: /Create & run experiment/ }));
    await waitFor(() => expect(mocks.submit).toHaveBeenCalledTimes(2));
    expect(mocks.create).toHaveBeenCalledTimes(1);
    expect(mocks.submit).toHaveBeenLastCalledWith('exp-1', expect.objectContaining({ plan: 'compare' }));
  });

  it('replaces the leftover experiment when the form changed before the retry', async () => {
    await fillAndWait();
    mocks.create.mockResolvedValueOnce({ id: 'exp-1' }).mockResolvedValueOnce({ id: 'exp-2' });
    mocks.remove.mockResolvedValue(undefined);
    mocks.submit.mockRejectedValueOnce(new Error('5xx'));
    mocks.submit.mockResolvedValue({ id: 'run-1' });
    await userEvent.click(launch());
    await waitFor(() => expect(mocks.submit).toHaveBeenCalledTimes(1));
    await userEvent.type(screen.getByLabelText(/^Experiment name/), ' v2');
    await userEvent.click(launch());
    await waitFor(() => expect(mocks.remove).toHaveBeenCalledWith('p-1', 'exp-1'));
    await waitFor(() => expect(mocks.submit).toHaveBeenLastCalledWith('exp-2', expect.anything()));
  });

  it('keeps launch disabled for viewers and says why', async () => {
    mocks.access.mockResolvedValue({ can_edit: false, can_manage: false });
    await (async () => {
      profileMock.mockResolvedValue(suggest({ task: null, target: null, reason: 'x' }));
      mocks.setupParams.mockResolvedValue(SCHEMA);
      renderPage();
      await userEvent.type(await screen.findByLabelText(/^Experiment name/), 'Churn');
    })();
    expect(await screen.findByText(/read-only/)).toBeInTheDocument();
    expect(launch()).toBeDisabled();
  });

  it('offers Retry when the setup schema fails to load', async () => {
    profileMock.mockResolvedValue(suggest({ task: null, target: null, reason: 'x' }));
    mocks.setupParams.mockRejectedValueOnce(new Error('boom'));
    mocks.setupParams.mockResolvedValue(SCHEMA);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument());
  });

  it('says how many non-CSV sources are not trainable', async () => {
    mocks.sources.mockResolvedValue([CSV, { id: 'ds-2', name: 'x.parquet', kind: 'parquet_upload', config: {} }]);
    profileMock.mockResolvedValue(suggest({ task: null, target: null, reason: 'x' }));
    renderPage();
    expect(await screen.findByTestId('hidden-sources')).toHaveTextContent(
      'Only CSV sources can be trained for now (1 source hidden).',
    );
  });

  it('uses the localized reason for a known reason_code and the server text for an unknown one', async () => {
    profileMock.mockResolvedValue({
      suggested_task: {
        task: 'regression',
        target: 'price',
        reason: 'English text',
        reason_code: 'continuous',
        params: { target: 'price', dtype: 'float64', unique: 40, rows: 100 },
      },
    });
    const { unmount } = renderPage();
    await waitFor(() =>
      expect(screen.getByTestId('task-suggestion')).toHaveTextContent(/continuous quantity, so this is regression/),
    );
    unmount();
    profileMock.mockResolvedValue({
      suggested_task: { task: 'regression', target: 'price', reason: 'English text', reason_code: 'unknown_code' },
    });
    renderPage();
    await waitFor(() => expect(screen.getByTestId('task-suggestion')).toHaveTextContent('English text'));
  });
});
