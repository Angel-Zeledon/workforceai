import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ProjectRuns } from './ProjectRuns';

const listForProject = vi.fn();
vi.mock('@/api/endpoints', () => ({
  runsApi: { listForProject: (...a: unknown[]) => listForProject(...a) },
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
  beforeEach(() => listForProject.mockReset());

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
    expect(await screen.findByText('Churn pipeline')).toBeInTheDocument();
    expect(screen.getByText('Logistic Regression')).toBeInTheDocument();
    expect(screen.getByText(/Accuracy 0\.93/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'abcdef12' })).toHaveAttribute(
      'href',
      '/runs/abcdef123456',
    );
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
});
