import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { GetStartedChecklist } from './GetStartedChecklist';
import { EmptyState } from './ui/EmptyState';
import { Database } from 'lucide-react';

const mocks = vi.hoisted(() => ({
  onboarding: vi.fn(),
  quickstart: vi.fn(),
  samples: vi.fn(),
}));

vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    onboardingApi: { get: mocks.onboarding },
    sampleDatasetsApi: {
      ...actual.sampleDatasetsApi,
      quickstart: mocks.quickstart,
      list: mocks.samples,
    },
  };
});

const EMPTY = {
  datasets: 0,
  pipelines: 0,
  runs: 0,
  succeeded_run_id: null,
  first_project_id: null,
  first_pipeline_spec_id: null,
};

function renderChecklist() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/home']}>
        <Routes>
          <Route path="/workspaces/:wsId/home" element={<GetStartedChecklist wsId="w1" />} />
          <Route path="/workspaces/:wsId/projects/:p/pipeline-studio/:s" element={<p>studio</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  mocks.onboarding.mockResolvedValue(EMPTY);
  mocks.samples.mockResolvedValue([]);
});

describe('GetStartedChecklist', () => {
  it('starts unticked and creates the sample project in one call', async () => {
    mocks.quickstart.mockResolvedValue({
      project_id: 'p1',
      project_name: 'Sample - diabetes',
      data_source_id: 'd1',
      dataset_id: 'ds1',
      pipeline_spec_id: 's1',
    });
    renderChecklist();
    expect(await screen.findByText('0 of 4 complete')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /try a sample dataset/i }));
    expect(mocks.quickstart).toHaveBeenCalledWith('w1');
    expect(await screen.findByText('studio')).toBeInTheDocument();
  });

  it('shows the quickstart error and stays on the page', async () => {
    mocks.quickstart.mockRejectedValue(new Error('sample exploded'));
    renderChecklist();
    await userEvent.click(await screen.findByRole('button', { name: /try a sample dataset/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('sample exploded');
    expect(screen.queryByText('studio')).toBeNull();
  });

  it('opens the sample browser from Browse samples', async () => {
    renderChecklist();
    await userEvent.click(await screen.findByRole('button', { name: /browse samples/i }));
    expect(await screen.findByText('Sample datasets')).toBeInTheDocument();
    expect(mocks.samples).toHaveBeenCalled();
  });

  it('offers the sample action whenever there is no pipeline yet', async () => {
    mocks.onboarding.mockResolvedValue({ ...EMPTY, datasets: 2 });
    renderChecklist();
    expect(await screen.findByText('1 of 4 complete')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /try a sample dataset/i })).toBeInTheDocument();
  });

  it('ticks steps from real data and hides the sample action once a pipeline exists', async () => {
    mocks.onboarding.mockResolvedValue({
      datasets: 1,
      pipelines: 1,
      runs: 1,
      succeeded_run_id: null,
      first_project_id: 'p1',
      first_pipeline_spec_id: 's1',
    });
    renderChecklist();
    expect(await screen.findByText('3 of 4 complete')).toBeInTheDocument();
    expect(screen.getByTestId('step-review')).toHaveAttribute('data-done', 'false');
    expect(screen.queryByRole('button', { name: /try a sample dataset/i })).toBeNull();
  });

  it('links Review results to the succeeded run results page', async () => {
    mocks.onboarding.mockResolvedValue({
      datasets: 1,
      pipelines: 1,
      runs: 2,
      succeeded_run_id: null,
      first_project_id: 'p1',
      first_pipeline_spec_id: 's1',
    });
    const { unmount } = renderChecklist();
    await screen.findByText('3 of 4 complete');
    unmount();
    mocks.onboarding.mockResolvedValue({
      datasets: 1,
      pipelines: 0,
      runs: 1,
      succeeded_run_id: 'r9',
      first_project_id: 'p1',
      first_pipeline_spec_id: null,
    });
    renderChecklist();
    await screen.findByText('3 of 4 complete');
    const link = screen.getByText('Review results').closest('a');
    expect(link).toHaveAttribute('href', '/runs/r9?tab=leaderboard');
  });

  it('shows an error state with retry instead of silently unticking', async () => {
    mocks.onboarding.mockRejectedValueOnce(new Error('api down'));
    renderChecklist();
    expect(await screen.findByRole('alert')).toHaveTextContent('api down');
    mocks.onboarding.mockResolvedValue(EMPTY);
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('0 of 4 complete')).toBeInTheDocument();
  });

  it('does not fetch when dismissed', async () => {
    localStorage.setItem('pycaret.getStarted.dismissed.w1', '1');
    renderChecklist();
    await Promise.resolve();
    expect(mocks.onboarding).not.toHaveBeenCalled();
  });
});

describe('EmptyState', () => {
  it('renders title, sentence and a single action', async () => {
    const onClick = vi.fn();
    render(
      <MemoryRouter>
        <EmptyState
          icon={Database}
          title="No datasets yet"
          description="Upload a CSV."
          action={{ label: 'Upload', onClick }}
        />
      </MemoryRouter>,
    );
    await userEvent.click(screen.getByRole('button', { name: 'Upload' }));
    expect(onClick).toHaveBeenCalled();
    expect(screen.getByText('No datasets yet')).toBeInTheDocument();
    expect(screen.getByRole('status')).toBeInTheDocument();
  });

  it('renders a link when `to` is set', () => {
    render(
      <MemoryRouter>
        <EmptyState icon={Database} title="T" description="D" action={{ label: 'Go', to: '/x' }} />
      </MemoryRouter>,
    );
    expect(screen.getByRole('link', { name: 'Go' })).toHaveAttribute('href', '/x');
  });
});
