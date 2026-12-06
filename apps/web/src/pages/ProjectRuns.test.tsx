import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ProjectRuns } from './ProjectRuns';

const listForProject = vi.fn();
const access = vi.fn();
vi.mock('@/api/endpoints', () => ({
  runsApi: { listForProject: (...a: unknown[]) => listForProject(...a) },
  projectMembersApi: { access: (...a: unknown[]) => access(...a) },
  describeApi: {
    models: () =>
      Promise.resolve([
        { id: 'lr', name: 'Logistic Regression' },
        { id: 'nb', name: 'Naive Bayes' },
      ]),
  },
}));

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/projects/p1/runs']}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/runs" element={<ProjectRuns />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('ProjectRuns', () => {
  beforeEach(() => {
    listForProject.mockReset();
    access.mockReset();
    access.mockResolvedValue({ can_edit: true, can_manage: false });
  });

  it('renders runs with pipeline, best model and metric', async () => {
    listForProject.mockResolvedValue({
      total: 1,
      limit: 20,
      offset: 0,
      items: [
        {
          id: 'abcdef123456',
          experiment_id: 'e1',
          experiment_name: 'exp',
          status: 'succeeded',
          pipeline_spec_id: 's1',
          pipeline_name: 'Churn pipeline',
          best_model_id: 'lr',
          best_model_name: 'Logistic Regression',
          primary_metric: 'Accuracy',
          primary_metric_value: 0.93,
          started_at: null,
          finished_at: null,
          duration_ms: null,
          created_at: '2026-11-01T10:00:00Z',
        },
      ],
    });
    renderPage();
    expect(await screen.findByRole('link', { name: 'Churn pipeline' })).toBeInTheDocument();
    expect(screen.getByText('Logistic Regression')).toBeInTheDocument();
    expect(screen.getByText(/Accuracy 0\.93/)).toBeInTheDocument();
    // Leads with the pipeline name; the id is only the tooltip.
    // A pipeline run opens in its pipeline (Results); its id stays the tooltip.
    expect(screen.getByRole('link', { name: 'Churn pipeline' }).getAttribute('href')).toMatch(
      /\/pipeline-studio\/s1\?step=results&run=abcdef123456$/,
    );
    expect(screen.getByRole('link', { name: 'Churn pipeline' })).toHaveAttribute('title', 'Run abcdef123456');
  });

  it('shows an empty state pointing to Pipelines', async () => {
    listForProject.mockResolvedValue({ total: 0, limit: 20, offset: 0, items: [] });
    renderPage();
    expect(await screen.findByText('No runs yet')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Go to Pipelines' })).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/pipeline-studio',
    );
  });

  it('resolves raw estimator ids and pills every status', async () => {
    const base = {
      experiment_id: 'e1',
      experiment_name: 'exp',
      pipeline_spec_id: null,
      pipeline_name: null,
      primary_metric: null,
      primary_metric_value: null,
      started_at: null,
      finished_at: null,
      duration_ms: null,
      created_at: '2026-11-01T10:00:00Z',
    };
    listForProject.mockResolvedValue({
      total: 2,
      limit: 20,
      offset: 0,
      items: [
        { ...base, id: 'aaaaaaaa1', status: 'running', best_model_id: 'nb', best_model_name: 'nb' },
        { ...base, id: 'bbbbbbbb2', status: 'succeeded', best_model_id: 'dummy', best_model_name: 'baseline' },
      ],
    });
    renderPage();
    expect(await screen.findByText('Naive Bayes')).toBeInTheDocument();
    expect(screen.getByText('Baseline')).toBeInTheDocument();
    expect(screen.getAllByText('running').find((e) => e.tagName === 'SPAN')?.className).toContain('pill-');
    expect(screen.getAllByText('succeeded').find((e) => e.tagName === 'SPAN')?.className).toContain('pill-');
  });

  const emptyPage = { total: 0, limit: 20, offset: 0, items: [] };

  it('sends the search to the server (debounced) instead of filtering one page', async () => {
    listForProject.mockResolvedValue(emptyPage);
    renderPage();
    await screen.findByText('No runs yet');
    await userEvent.type(screen.getByRole('searchbox'), 'churn');
    await waitFor(() =>
      expect(listForProject).toHaveBeenLastCalledWith('p1', expect.objectContaining({ q: 'churn', offset: 0 })),
    );
    // Typing five characters must not fire five requests.
    const withQ = listForProject.mock.calls.filter(([, p]) => p.q);
    expect(withQ).toHaveLength(1);
    expect(await screen.findByText('No runs match these filters.')).toBeInTheDocument();
  });

  it('offers Retry when the list fails to load', async () => {
    listForProject.mockRejectedValueOnce(new Error('boom'));
    listForProject.mockResolvedValue(emptyPage);
    renderPage();
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load runs.');
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('No runs yet')).toBeInTheDocument();
  });

  it('hides Train and the empty-state call to action from viewers and while the role loads', async () => {
    access.mockResolvedValue({ can_edit: false, can_manage: false });
    listForProject.mockResolvedValue(emptyPage);
    renderPage();
    await screen.findByText('No runs yet');
    await waitFor(() => expect(access).toHaveBeenCalled());
    expect(screen.queryByRole('link', { name: 'Train' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Go to Pipelines' })).not.toBeInTheDocument();
  });

  it('shows Train to editors', async () => {
    listForProject.mockResolvedValue(emptyPage);
    renderPage();
    expect(await screen.findByRole('link', { name: 'Train' })).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/pipeline-studio',
    );
  });
  it('marks runs logged from code and compares up to the picked ones', async () => {
    const base = {
      experiment_id: 'e1',
      experiment_name: 'exp',
      pipeline_spec_id: null,
      pipeline_name: null,
      best_model_id: null,
      best_model_name: null,
      started_at: null,
      finished_at: null,
      duration_ms: null,
      created_at: '2026-11-01T10:00:00Z',
      status: 'succeeded',
    };
    listForProject.mockResolvedValue({
      total: 3,
      limit: 20,
      offset: 0,
      items: [
        { ...base, id: 'c1', source: 'code', tracking_name: 'baseline', primary_metric: 'loss', primary_metric_value: 0.25 },
        { ...base, id: 'c2', source: 'code', tracking_name: 'wider', primary_metric: 'loss', primary_metric_value: 0.2 },
        { ...base, id: 'a1', source: null, tracking_name: null, primary_metric: null, primary_metric_value: null },
      ],
    });
    renderPage();
    expect(await screen.findByRole('link', { name: 'baseline' })).toHaveAttribute('href', '/runs/c1');
    expect(screen.getAllByText('From code')).toHaveLength(2);
    expect(screen.getByText(/loss 0\.25/)).toBeInTheDocument();
    // AutoML runs cannot be picked.
    expect(screen.getAllByRole('checkbox')).toHaveLength(2);
    expect(screen.queryByRole('link', { name: /^Compare/ })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select baseline to compare' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Select wider to compare' }));
    expect(screen.getByRole('link', { name: 'Compare (2)' })).toHaveAttribute(
      'href',
      '/workspaces/w1/projects/p1/tracking/compare?runs=c1,c2',
    );
  });
});
