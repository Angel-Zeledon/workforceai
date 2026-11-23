/**
 * The owner's journeys through the flow bar, with the real tracking: look at a
 * run's results, go to another step, come back to exactly what was left.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Link, MemoryRouter, useLocation } from 'react-router-dom';
import { FlowBar } from '@/components/FlowBar';
import { useTrackFlow } from '@/hooks/useTrackFlow';
import { resetFlowMemory } from '@/nav/flowMemory';
import { useNavContext } from '@/nav/useNavContext';
import { useAuthStore } from '@/state/auth';

interface FakeRun {
  id: string;
  status: string;
  created_at: string;
  best_model_id: string | null;
  experiment_id: string;
  pipeline_spec_id: string | null;
}
const run = (id: string, over: Partial<FakeRun> = {}): FakeRun => ({
  id,
  status: 'succeeded',
  created_at: '2026-01-01',
  best_model_id: 'lr',
  experiment_id: 'e1',
  pipeline_spec_id: 's1',
  ...over,
});

const db = vi.hoisted(() => ({ runs: new Map<string, unknown>(), listed: [] as string[] }));
const notFound = () => Object.assign(new Error('gone'), { response: { status: 404 } });

vi.mock('@/api/endpoints', () => ({
  workspacesApi: { get: async (id: string) => ({ id, name: 'W' }) },
  projectsApi: { get: async (ws: string, id: string) => ({ id, workspace_id: ws, name: 'P' }) },
  runsApi: {
    get: async (id: string) => {
      const r = db.runs.get(id);
      if (!r) throw notFound();
      return { ...(r as object), workspace_id: 'w1', project_id: 'p1' };
    },
    listForProject: async () => ({
      items: db.listed.map((id) => db.runs.get(id)),
      total: db.listed.length,
      limit: 50,
      offset: 0,
    }),
  },
  trialsApi: { get: async (id: string) => ({ id, run_id: 'old', workspace_id: 'w1', name: null, model_id: 'lr' }) },
  deploymentsApi: { get: vi.fn(), list: async () => [] },
  registryApi: { get: vi.fn() },
  pipelineSpecsApi: {
    get: async (id: string) => ({ id, family_id: 'f1', experiment_id: 'e1', name: 'A' }),
    listForProject: async () => [{ id: 's2', family_id: 'f1', experiment_id: 'e1', created_at: '2026-01-02' }],
  },
  dataSourcesApi: { get: async (id: string) => ({ id, name: 'd' }), list: async () => [{ id: 'd1' }] },
  experimentsApi: { get: vi.fn() },
}));

function Shell({ links }: { links: string[] }) {
  const nav = useNavContext();
  useTrackFlow(nav);
  const { pathname, search } = useLocation();
  const onRun = nav.route?.id === 'project.run' || nav.route?.parent === 'project.run';
  return (
    <>
      <p data-testid="where">{pathname + search}</p>
      {links.map((to) => (
        <Link key={to} to={to}>
          {`go ${to}`}
        </Link>
      ))}
      {nav.wsId && nav.projectId && nav.route && (
        <FlowBar
          wsId={nav.wsId}
          projectId={nav.projectId}
          routeId={nav.route.id}
          pipelineId={nav.params.specId ?? nav.entities.run?.pipeline_spec_id}
          runStatus={nav.entities.run?.status}
          runId={onRun ? nav.params.runId : undefined}
          runExperimentId={onRun ? nav.entities.run?.experiment_id : undefined}
          runSpecId={onRun ? nav.entities.run?.pipeline_spec_id : undefined}
        />
      )}
    </>
  );
}

function start(url: string, links: string[] = []) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[url]}>
        <Shell links={links} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const where = () => screen.getByTestId('where').textContent;
const step = (key: string) => screen.findByTestId(`flowbar-${key}`);
async function goTo(key: string, expected: string) {
  await waitFor(() => expect(screen.getByTestId(`flowbar-${key}`)).toHaveAttribute('href', expected));
  await userEvent.click(screen.getByTestId(`flowbar-${key}`));
  expect(where()).toBe(expected);
}

const P = '/workspaces/w1/projects/p1';

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  resetFlowMemory();
  useAuthStore.setState({ user: { id: 'u1' } as never });
  db.runs.clear();
  db.runs.set('new', run('new', { created_at: '2026-02-01' }));
  db.listed = ['new'];
});

describe('the flow bar brings you back', () => {
  it('an old run without best model, outside the newest 50: Results -> Train -> Results', async () => {
    db.runs.set('old', run('old', { best_model_id: null, pipeline_spec_id: 's1' }));
    const left = '/runs/old?tab=leaderboard&sort=-AUC&pick=aaaa';
    start(left);
    await step('train');
    await goTo('train', '/runs/old?tab=log');
    await goTo('compare', left);
  });

  it('through every other step, and after a reload', async () => {
    db.runs.set('old', run('old'));
    const left = '/runs/old?tab=compare&a=t1&b=t2';
    const first = start(left);
    await step('pipeline');
    await goTo('pipeline', `${P}/pipeline-studio/s1`);
    await goTo('deploy', '/workspaces/w1/deployments?project=p1');
    await goTo('compare', left);
    await goTo('deploy', '/workspaces/w1/deployments?project=p1');
    first.unmount();
    resetFlowMemory();
    start(`${P}/runs`);
    await step('compare');
    await goTo('compare', left);
  });

  it('a failed run keeps its own Train and Results', async () => {
    db.runs.set('bad', run('bad', { status: 'failed', best_model_id: null }));
    start('/runs/bad');
    await step('compare');
    await goTo('compare', '/runs/bad?tab=leaderboard');
    await goTo('train', '/runs/bad?tab=log');
  });

  it('the run being trained is found again from the pipeline editor, with the part that was open', async () => {
    db.runs.set('live', run('live', { status: 'running', best_model_id: null }));
    const editor = `${P}/pipeline-studio/s2?stage=models`;
    start(editor, ['/runs/live?tab=log']);
    await screen.findByTestId('flow-bar');
    await userEvent.click(screen.getByText('go /runs/live?tab=log'));
    await screen.findByTestId('flow-bar');
    await goTo('pipeline', editor);
    await goTo('train', '/runs/live?tab=log');
  });

  it('a deleted run falls back to the newest one', async () => {
    db.runs.set('old', run('old'));
    const first = start('/runs/old?tab=leaderboard');
    await step('compare');
    await waitFor(() =>
      expect(screen.getByTestId('flowbar-compare')).toHaveAttribute('href', '/runs/old?tab=leaderboard'),
    );
    first.unmount();
    db.runs.delete('old');
    start(`${P}/runs`);
    await waitFor(() =>
      expect(screen.getByTestId('flowbar-compare')).toHaveAttribute('href', '/runs/new?tab=leaderboard'),
    );
  });

  it('with no runs at all, Results is the runs list (its empty state says what to do)', async () => {
    db.runs.clear();
    db.listed = [];
    start(`${P}/pipeline-studio`);
    await step('compare');
    expect(screen.getByTestId('flowbar-compare')).toHaveAttribute('href', `${P}/runs`);
  });
});
