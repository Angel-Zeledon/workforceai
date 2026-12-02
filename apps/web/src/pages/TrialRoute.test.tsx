import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const getRun = vi.hoisted(() => vi.fn());
vi.mock('@/api/endpoints', () => ({
  runsApi: { get: getRun },
  describeApi: {},
  pipelinesApi: {},
  plotsApi: {},
  trialsApi: {},
}));
vi.mock('react-plotly.js', () => ({ default: () => null }));

import { TrialRoute } from './TrialDetail';

function Where() {
  const loc = useLocation();
  return <div data-testid="where">{`${loc.pathname}${loc.search}`}</div>;
}

describe('/runs/:runId/trials/:trialId', () => {
  it('opens a model of a pipeline’s run inside that pipeline’s Results', async () => {
    getRun.mockResolvedValue({
      id: 'r1',
      workspace_id: 'w1',
      project_id: 'p1',
      pipeline_spec_id: 'spec1',
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/runs/r1/trials/t9?mtab=plots']}>
          <Routes>
            <Route path="/runs/:runId/trials/:trialId" element={<TrialRoute />} />
            <Route path="/workspaces/:ws/projects/:p/pipeline-studio/:specId" element={<p>studio-page</p>} />
          </Routes>
          <Where />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('studio-page')).toBeInTheDocument();
    const where = screen.getByTestId('where').textContent;
    expect(where).toContain('/pipeline-studio/spec1');
    expect(where).toContain('step=results');
    expect(where).toContain('run=r1');
    expect(where).toContain('model=t9');
    expect(where).toContain('mtab=plots');
  });
});
