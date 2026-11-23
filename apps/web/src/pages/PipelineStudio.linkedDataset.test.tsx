/**
 * Regression: opening the Studio for a spec whose dataset IS linked froze the
 * tab once the dataset profile loaded. The fixtures are real API responses
 * captured from the dev stack (sample dataset "juice", classification,
 * target Purchase), and the whole authenticated app (AuthGate + Layout +
 * StrictMode) is rendered through the real endpoints module, so the page
 * sees exactly what the browser saw.
 */
import { describe, expect, it, vi } from 'vitest';
import { Profiler, StrictMode } from 'react';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import App from '@/App';
import { useAuthStore } from '@/state/auth';
import spec from './__fixtures__/pipeline-studio-juice/spec.json';
import profile from './__fixtures__/pipeline-studio-juice/profile.json';
import experiment from './__fixtures__/pipeline-studio-juice/experiment.json';
import catalog from './__fixtures__/pipeline-studio-juice/catalog.json';
import models from './__fixtures__/pipeline-studio-juice/models.json';
import metrics from './__fixtures__/pipeline-studio-juice/metrics.json';
import versions from './__fixtures__/pipeline-studio-juice/versions.json';
import me from './__fixtures__/pipeline-studio-juice/me.json';

// App pulls in Plotly, which touches these at import time; jsdom lacks them.
vi.hoisted(() => {
  if (!window.URL.createObjectURL) {
    Object.defineProperty(window.URL, 'createObjectURL', { value: () => 'blob:stub' });
  }
});

const WS_ID = '56703fbe-08f9-4bb5-a293-a04eba4309e8';

const requested: string[] = [];

function respond(url: string): unknown {
  if (url === '/setup/status') return { is_bootstrapped: true, user_count: 1, workspace_count: 1 };
  if (url === '/auth/me') return me;
  if (url === '/workspaces') return [{ id: WS_ID, name: 'Studio demo' }];
  if (url === `/pipeline-specs/${spec.id}`) return spec;
  if (url === `/pipeline-specs/family/${spec.family_id}/versions`) return versions;
  if (url === '/pipeline-steps/catalog') return catalog;
  if (url === `/projects/${experiment.project_id}/experiments/${experiment.id}`) return experiment;
  if (url === `/experiments/${experiment.id}/runs`) return [];
  if (url === `/data-sources/${spec.data_source_id}/profile`) return profile;
  if (url === '/describe/models') return models;
  if (url === '/describe/metrics') return metrics;
  return null;
}

vi.mock('@/components/TrainingChart', () => ({ TrainingChart: () => null }));
vi.mock('@/api/client', async () => {
  const actual = await vi.importActual<typeof import('@/api/client')>('@/api/client');
  const call = (url: string) => {
    requested.push(url);
    const data = respond(url);
    if (data === null) {
      return Promise.reject(Object.assign(new Error(`unmocked ${url}`), { response: { status: 404 } }));
    }
    // Hand out a fresh copy, like a real network response would.
    return Promise.resolve({ data: JSON.parse(JSON.stringify(data)) });
  };
  return {
    ...actual,
    api: { get: call, post: call, put: call, patch: call, delete: call },
  };
});

describe('<PipelineStudio> with a linked dataset (full app shell)', () => {
  it('settles after the dataset profile loads (no render loop)', async () => {
    useAuthStore.setState({ accessToken: 'test-token', refreshToken: 'r' });
    let commits = 0;
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false, staleTime: 30_000 } },
    });
    render(
      <StrictMode>
        <Profiler id="app" onRender={() => (commits += 1)}>
          <QueryClientProvider client={qc}>
            <MemoryRouter
              initialEntries={[
                `/workspaces/${WS_ID}/projects/${experiment.project_id}/pipeline-studio/${spec.id}`,
              ]}
            >
              <App />
            </MemoryRouter>
          </QueryClientProvider>
        </Profiler>
      </StrictMode>,
    );

    expect(
      await screen.findByRole('heading', { name: spec.name }, { timeout: 20_000 }),
    ).toBeInTheDocument();
    // The dataset node only renders once the profile is in.
    expect((await screen.findAllByText(/1,070 rows/, {}, { timeout: 20_000 }))[0]).toBeInTheDocument();
    expect(requested).toContain(`/data-sources/${spec.data_source_id}/profile`);

    // Give any effect-driven loop time to show itself, then require the
    // commit count to have stopped growing.
    await new Promise((r) => setTimeout(r, 1000));
    const settled = commits;
    await new Promise((r) => setTimeout(r, 300));
    expect(commits).toBe(settled);
    expect(commits).toBeLessThan(100);
    expect(requested).toContain('/describe/models');
  }, 60_000);
});
