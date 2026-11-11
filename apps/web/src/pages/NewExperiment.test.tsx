import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { NewExperiment } from './NewExperiment';

const profileMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'WS' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'p-1', name: 'Proj' }) },
  dataSourcesApi: {
    list: () =>
      Promise.resolve([
        {
          id: 'ds-1',
          name: 'churn.csv',
          kind: 'csv_upload',
          config: { rows: 100, columns: ['age', 'churn'] },
        },
      ]),
    profile: (id: string, n: number, targetColumn?: string) => profileMock(id, n, targetColumn),
  },
  templatesApi: { list: () => Promise.resolve({ items: [] }) },
  describeApi: { setupParams: () => new Promise(() => {}) },
  experimentsApi: {},
  runsApi: {},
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

describe('NewExperiment task suggestion', () => {
  beforeEach(() => profileMock.mockReset());

  it('pre-selects the suggested task when the suggestion has a target', async () => {
    profileMock.mockResolvedValue(
      suggest({ task: 'regression', target: 'price', reason: 'price is continuous.' }),
    );
    renderPage();
    await waitFor(() => expect(pill(/^Regression/)).toHaveAttribute('aria-pressed', 'true'), {
      timeout: 5000,
    });
    expect(screen.getByTestId('task-suggestion')).toHaveTextContent('price is continuous.');
  });

  it('pre-selects nothing when no target is known, but shows the reason', async () => {
    profileMock.mockResolvedValue(
      suggest({ task: 'clustering', target: null, reason: 'No target column is recorded.' }),
    );
    renderPage();
    await waitFor(() =>
      expect(screen.getByTestId('task-suggestion')).toHaveTextContent('No target column is recorded.'),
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
    const select = await screen.findByLabelText(/Target column/);
    await waitFor(() => expect(profileMock).toHaveBeenCalledWith('ds-1', 25, undefined));
    await userEvent.selectOptions(select, 'age');
    await waitFor(() => expect(profileMock).toHaveBeenCalledWith('ds-1', 25, 'age'));
    await waitFor(() => expect(pill(/^Regression/)).toHaveAttribute('aria-pressed', 'true'));
  });
});
