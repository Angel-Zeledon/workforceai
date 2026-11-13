import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';

vi.mock('@/api/endpoints', () => ({
  deploymentsApi: {
    get: () =>
      Promise.resolve({
        id: 'd1',
        workspace_id: 'ws-1',
        endpoint_slug: 'my-endpoint',
        status: 'active',
        auth_mode: 'api_key',
        pipeline_id: null,
        inference_count: 7,
        error_count: 0,
        p50_latency_ms: null,
        p95_latency_ms: null,
        last_inference_at: null,
        created_at: '2026-01-01T00:00:00Z',
      }),
    remove: () => Promise.resolve(),
  },
  pipelinesApi: { get: () => Promise.resolve(null) },
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'WS' }) },
  projectsApi: { get: () => Promise.resolve({ id: 'p1', name: 'Proj', tags: [] }) },
  experimentsApi: {
    get: () =>
      Promise.resolve({
        id: 'e1',
        name: 'Exp',
        task: 'classification',
        target: 'y',
        setup_params: { session_id: 42 },
      }),
  },
  runsApi: {
    listForExperiment: () =>
      Promise.resolve([
        {
          id: 'r1',
          status: 'succeeded',
          snapshot: { plan: 'compare', sklearn_dataset: 'iris-sample' },
          duration_ms: 1500,
          created_at: '2026-01-01T00:00:00Z',
        },
      ]),
    trial: (_run: string, id: string) =>
      Promise.resolve({
        id,
        model_id: `model-${id}`,
        rank: 1,
        is_best: id === 'ta',
        task: 'regression',
        metrics: { R2: id === 'ta' ? 0.9 : 0.8 },
        pipeline_tree: null,
      }),
    trialPlot: () => Promise.resolve({ figure: null }),
  },
  dataSourcesApi: { list: () => Promise.resolve([]) },
  describeApi: { models: () => Promise.resolve([]) },
}));

vi.mock('@/components/PredictTester', () => ({ PredictTester: () => <div>predict-tester</div> }));
vi.mock('@/components/DeploymentVersionsCard', () => ({
  DeploymentVersionsCard: () => <div>versions-card</div>,
}));
vi.mock('@/components/PredictionLogsCard', () => ({
  PredictionLogsCard: () => <div>predictions-card</div>,
}));
vi.mock('@/components/DriftReportsCard', () => ({ DriftReportsCard: () => <div>drift-card</div> }));
vi.mock('@/components/monitoring/DriftAlertsPanel', () => ({
  DriftAlertsPanel: () => <div>drift-alerts-panel</div>,
}));
vi.mock('@/components/deploy/BatchPredictPanel', () => ({
  BatchPredictPanel: ({ active }: { active: boolean }) => (
    <div>batch-predict-panel {active ? 'active' : 'inactive'}</div>
  ),
}));
vi.mock('@/components/monitoring/RetrainingPanel', () => ({
  RetrainingPanel: () => <div>retraining-panel</div>,
}));
vi.mock('@/components/PipelineDiagram', () => ({ PipelineDiagram: () => <div>pipeline-diagram</div> }));
vi.mock('@/components/PlotlyFigure', () => ({ PlotlyFigure: () => <div>plotly-figure</div> }));

import { DeploymentDetail } from './DeploymentDetail';
import { ExperimentDetail } from './ExperimentDetail';
import { TrialCompare } from './TrialCompare';

function renderAt(el: ReactElement, path: string, route: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={el} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('tabbed pages render each tab', () => {
  it('DeploymentDetail: Test, Batch predict, Versions, Predictions, Drift, Retraining (tester stays mounted)', async () => {
    const user = userEvent.setup();
    renderAt(<DeploymentDetail />, '/deployments/d1', '/deployments/:deploymentId');
    expect(await screen.findByText('predict-tester')).toBeVisible();
    // Not mounted until first opened, then kept mounted so a running job keeps polling.
    expect(screen.queryByText(/batch-predict-panel/)).toBeNull();
    await user.click(screen.getByRole('tab', { name: 'Batch predict' }));
    expect(screen.getByText('batch-predict-panel active')).toBeVisible();
    await user.click(screen.getByRole('tab', { name: 'Versions' }));
    expect(screen.getByText('versions-card')).toBeInTheDocument();
    // Hidden, not unmounted: its form state survives tab switches.
    expect(screen.getByText('predict-tester')).not.toBeVisible();
    await user.click(screen.getByRole('tab', { name: 'Predictions' }));
    expect(screen.getByText('predictions-card')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Drift' }));
    expect(screen.getByText('drift-card')).toBeInTheDocument();
    expect(screen.getByText('drift-alerts-panel')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: 'Retraining' }));
    expect(screen.getByText('retraining-panel')).toBeInTheDocument();
    expect(screen.getByText('batch-predict-panel active')).not.toBeVisible();
    await user.click(screen.getByRole('tab', { name: 'Test' }));
    expect(screen.getByText('predict-tester')).toBeVisible();
  });

  it('ExperimentDetail: Runs and Setup parameters', async () => {
    const user = userEvent.setup();
    renderAt(
      <ExperimentDetail />,
      '/workspaces/ws-1/projects/p1/experiments/e1',
      '/workspaces/:wsId/projects/:projectId/experiments/:experimentId',
    );
    expect(await screen.findByText('iris-sample')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /setup parameters/i }));
    expect(screen.getByText('session_id')).toBeInTheDocument();
    expect(screen.queryByText('iris-sample')).not.toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /runs/i }));
    expect(await screen.findByText('iris-sample')).toBeInTheDocument();
  });

  it('TrialCompare: Metrics, Pipeline structure, Diagnostics', async () => {
    const user = userEvent.setup();
    renderAt(<TrialCompare />, '/runs/r1/compare?a=ta&b=tb', '/runs/:runId/compare');
    expect(await screen.findByText('R2')).toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /pipeline structure/i }));
    expect(screen.getAllByText('pipeline-diagram')).toHaveLength(2);
    expect(screen.queryByText('R2')).not.toBeInTheDocument();
    await user.click(screen.getByRole('tab', { name: /diagnostics/i }));
    expect(screen.getAllByText('plotly-figure').length).toBeGreaterThan(0);
  });
});
