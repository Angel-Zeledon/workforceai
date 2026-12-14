/**
 * PKG-F behaviour: schedules name their targets and explain failures, every
 * action reports back, native confirm() is gone, and read-only roles see no
 * write controls (schedules, webhooks, templates, git).
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import { useAuthStore } from '@/state/auth';

const m = vi.hoisted(() => ({
  schedules: vi.fn(),
  runNow: vi.fn(),
  patchSchedule: vi.fn(),
  createSchedule: vi.fn(),
  removeSchedule: vi.fn(),
  deployments: vi.fn(),
  webhooks: vi.fn(),
  testHook: vi.fn(),
  createHook: vi.fn(),
  removeHook: vi.fn(),
  templates: vi.fn(),
  removeTemplate: vi.fn(),
  git: vi.fn(),
  members: vi.fn(),
  featureViews: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  schedulesApi: {
    list: m.schedules,
    patch: m.patchSchedule,
    remove: m.removeSchedule,
    runNow: m.runNow,
    create: m.createSchedule,
  },
  templatesApi: { list: m.templates, remove: m.removeTemplate, create: vi.fn() },
  webhooksApi: {
    list: m.webhooks,
    patch: vi.fn(),
    remove: m.removeHook,
    test: m.testHook,
    create: m.createHook,
  },
  gitApi: { list: m.git, delete: vi.fn(), publish: vi.fn(), patch: vi.fn(), create: vi.fn() },
  projectsApi: { list: vi.fn().mockResolvedValue([{ id: 'p1', name: 'Churn' }]) },
  experimentsApi: {
    list: vi.fn().mockResolvedValue([{ id: 'e1', name: 'baseline', data_source_id: null }]),
  },
  deploymentsApi: { list: m.deployments },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
  secretsApi: { list: vi.fn().mockResolvedValue([]) },
  membersApi: { list: m.members },
  featureStoreApi: { list: m.featureViews },
}));

import { Schedules } from './Schedules';
import { Webhooks, isHttpUrl } from './Webhooks';
import { ExperimentTemplates, parseSetupParams } from './ExperimentTemplates';
import { GitRepositories } from './GitRepositories';

function renderAt(el: ReactElement, page: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/workspaces/ws-1/${page}`]}>
        <Routes>
          <Route path={`/workspaces/:wsId/${page}`} element={el} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const WHEN = '2026-11-01T10:00:00Z';
const confirmSpy = vi.spyOn(window, 'confirm');

beforeEach(() => {
  vi.clearAllMocks();
  useAuthStore.setState({ user: { id: 'u1', is_superuser: true } as never });
  m.members.mockResolvedValue([]);
  m.deployments.mockResolvedValue([{ id: 'dep-1', endpoint_slug: 'churn-live', status: 'active' }]);
  m.webhooks.mockResolvedValue({ items: [] });
  m.templates.mockResolvedValue({ items: [] });
  m.git.mockResolvedValue([]);
  m.featureViews.mockResolvedValue([{ id: 'fv-1', name: 'customer_stats', version: 2 }]);
});

const SCHEDULE = {
  id: '3f2a9c10-aaaa-bbbb-cccc-111122223333',
  workspace_id: 'ws-1',
  kind: 'drift_monitor',
  target_id: 'dep-1',
  schedule: { interval_seconds: 21600 },
  spec: null,
  enabled: true,
  last_run_at: WHEN,
  last_status: 'error',
  last_error: 'RuntimeError: boom',
  last_error_code: 'schedule_run_failed',
  last_error_params: { error_type: 'RuntimeError' },
  last_run_run_id: null,
};

describe('Schedules', () => {
  it('shows names and plain words instead of ids, enums and raw seconds', async () => {
    m.schedules.mockResolvedValue({
      items: [SCHEDULE, { ...SCHEDULE, id: 's2', kind: 'drift_check', target_id: 'ws-1', schedule: { cron: '30 6 * * *' }, last_status: 'ok', last_error: null, last_error_code: null }],
    });
    renderAt(<Schedules />, 'schedules');
    await screen.findByText('churn-live');
    expect(screen.getByText('Every 6 hours')).toBeInTheDocument();
    expect(screen.getByText('Drift snapshot (legacy)')).toBeInTheDocument();
    expect(screen.queryByText(/drift_monitor/)).not.toBeInTheDocument();
    expect(screen.queryByText(/3f2a9c10/)).not.toBeInTheDocument();
    expect(screen.getByText(/Every day at .* UTC/)).toBeInTheDocument();
    // The reason for the failed run, in words, with the technical text on hover.
    const why = screen.getByText('The last run failed. Hover for the technical detail.');
    expect(why).toHaveAttribute('title', 'RuntimeError: boom');
    // UTC is stated, in the page and next to the form.
    expect(screen.getAllByText(/UTC/).length).toBeGreaterThan(1);
  });

  it('lists a fairness check by name, lets it be paused and run, and does not offer it in the form', async () => {
    const FAIR = { ...SCHEDULE, id: 'f1', kind: 'fairness_check', schedule: { interval_seconds: 21600 }, last_status: 'ok', last_error: null, last_error_code: null };
    m.schedules.mockResolvedValue({ items: [FAIR] });
    m.patchSchedule.mockResolvedValue({ ...FAIR, enabled: false });
    m.runNow.mockResolvedValue(FAIR);
    renderAt(<Schedules />, 'schedules');
    await screen.findByText('churn-live');
    expect(screen.getByText('Fairness check')).toBeInTheDocument();
    expect(screen.queryByText(/fairness_check/)).not.toBeInTheDocument();
    expect(screen.getByText('Every 6 hours')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('checkbox', { name: /Enabled: Fairness check/ }));
    await waitFor(() => expect(m.patchSchedule).toHaveBeenCalled());
    expect(m.patchSchedule.mock.calls[0][1]).toMatchObject({ enabled: false });
    await userEvent.click(screen.getByRole('button', { name: /Run now: Fairness check/ }));
    expect(await screen.findByText(/finished correctly/)).toBeInTheDocument();
    const options = within(screen.getByLabelText('Kind')).getAllByRole('option').map((o) => o.textContent);
    expect(options).not.toContain('Fairness check');
  });

  it('labels a scheduled feature refresh and names its feature view', async () => {
    m.schedules.mockResolvedValue({
      items: [
        {
          ...SCHEDULE,
          id: 's3',
          kind: 'feature_materialize',
          target_id: 'fv-1',
          schedule: { interval_seconds: 3600 },
          last_status: 'ok',
          last_error: null,
          last_error_code: null,
          last_error_params: undefined,
        },
      ],
    });
    renderAt(<Schedules />, 'schedules');
    expect(await screen.findByText('customer_stats v2')).toBeInTheDocument();
    expect(screen.getAllByText('Refresh feature values').length).toBeGreaterThan(0);
    expect(m.featureViews).toHaveBeenCalledWith('ws-1', { include_archived: true });
    expect(screen.queryByText('Other task')).not.toBeInTheDocument();
    expect(screen.queryByText(/feature_materialize/)).not.toBeInTheDocument();
  });

  it('does not offer the legacy drift snapshot kind in the form', async () => {
    m.schedules.mockResolvedValue({ items: [] });
    renderAt(<Schedules />, 'schedules');
    const kind = await screen.findByLabelText('Kind');
    const options = within(kind).getAllByRole('option').map((o) => o.textContent);
    expect(options).toEqual(['Retrain', 'Alert rule check', 'Batch predict', 'Refresh dataset']);
  });

  it('creates with a unit picker: 2 hours is sent as 7200 seconds', async () => {
    m.schedules.mockResolvedValue({ items: [] });
    m.createSchedule.mockResolvedValue({ ...SCHEDULE });
    renderAt(<Schedules />, 'schedules');
    await screen.findByRole('option', { name: 'Churn / baseline' });
    await userEvent.selectOptions(screen.getByLabelText('Experiment'), 'e1');
    const amount = screen.getByLabelText('How many');
    await userEvent.clear(amount);
    await userEvent.type(amount, '2');
    await userEvent.click(screen.getByRole('button', { name: 'Create schedule' }));
    await waitFor(() => expect(m.createSchedule).toHaveBeenCalled());
    expect(m.createSchedule.mock.calls[0][1].schedule).toEqual({ interval_seconds: 7200 });
    expect(await screen.findByText('Schedule created.')).toBeInTheDocument();
  });

  it('run now reports the outcome and refreshes', async () => {
    m.schedules.mockResolvedValue({ items: [{ ...SCHEDULE, last_status: 'ok', last_error: null, last_error_code: null }] });
    m.runNow.mockResolvedValue({ ...SCHEDULE, last_status: 'ok', last_error: null, last_error_code: null });
    renderAt(<Schedules />, 'schedules');
    await userEvent.click(await screen.findByRole('button', { name: /Run now: Drift snapshot/ }));
    expect(await screen.findByText(/finished correctly/)).toBeInTheDocument();
    expect(m.schedules.mock.calls.length).toBeGreaterThan(1);
  });

  it('run now says so when the run fails', async () => {
    m.schedules.mockResolvedValue({ items: [SCHEDULE] });
    m.runNow.mockResolvedValue(SCHEDULE);
    renderAt(<Schedules />, 'schedules');
    await userEvent.click(await screen.findByRole('button', { name: /Run now: Drift snapshot/ }));
    expect(await screen.findByText(/but it failed\. The last run failed/)).toBeInTheDocument();
  });

  it('deleting asks in a dialog that names the schedule, never window.confirm', async () => {
    m.schedules.mockResolvedValue({ items: [SCHEDULE] });
    m.removeSchedule.mockResolvedValue(undefined);
    renderAt(<Schedules />, 'schedules');
    await userEvent.click(await screen.findByRole('button', { name: /Delete: Drift snapshot/ }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/Drift snapshot \(legacy\) · churn-live/)).toBeInTheDocument();
    expect(within(dialog).queryByText(/3f2a9c10/)).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(m.removeSchedule).toHaveBeenCalled());
    expect(m.removeSchedule.mock.calls[0][0]).toBe(SCHEDULE.id);
    expect(confirmSpy).not.toHaveBeenCalled();
    expect(await screen.findByText(/Schedule deleted/)).toBeInTheDocument();
  });

  it('a viewer sees the list but no write controls', async () => {
    useAuthStore.setState({ user: { id: 'u1', is_superuser: false } as never });
    m.members.mockResolvedValue([{ user_id: 'u1', role: 'viewer' }]);
    m.schedules.mockResolvedValue({ items: [SCHEDULE] });
    renderAt(<Schedules />, 'schedules');
    await screen.findByText('churn-live');
    await screen.findByText(/Only workspace admins can create/);
    expect(screen.queryByRole('button', { name: /Run now/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Create schedule' })).not.toBeInTheDocument();
    expect(screen.getByRole('checkbox')).toBeDisabled();
  });

  it('a failing list has a retry button', async () => {
    m.schedules.mockRejectedValueOnce(new Error('down')).mockResolvedValue({ items: [] });
    renderAt(<Schedules />, 'schedules');
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/No schedules yet/)).toBeInTheDocument();
  });
});

const HOOK = {
  id: 'w1',
  workspace_id: 'ws-1',
  url: 'https://hooks.example.com/a',
  event_types: ['run.failed'],
  has_secret: true,
  filters: null,
  enabled: true,
  last_fired_at: WHEN,
  last_status_code: 200,
  last_error: null,
};

describe('Webhooks', () => {
  it('validates http(s) URLs', () => {
    expect(isHttpUrl('https://a.example/x')).toBe(true);
    expect(isHttpUrl(' http://localhost:9000/hook ')).toBe(true);
    for (const bad of ['', 'ftp://a.example', 'a.example/hook', 'https://', 'javascript:alert(1)']) {
      expect(isHttpUrl(bad)).toBe(false);
    }
  });

  it('the form blocks a bad URL and keeps the secret out of autofill', async () => {
    renderAt(<Webhooks />, 'webhooks');
    const url = await screen.findByLabelText('Target URL');
    await userEvent.type(url, 'not-a-url');
    expect(screen.getByText(/starts with|start with http/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create webhook' })).toBeDisabled();
    expect(screen.getByLabelText(/Shared secret/)).toHaveAttribute('autocomplete', 'new-password');
    await userEvent.clear(url);
    await userEvent.type(url, 'https://ok.example/hook');
    expect(screen.getByRole('button', { name: 'Create webhook' })).toBeEnabled();
  }, 20000);

  it('Send test shows the HTTP answer', async () => {
    m.webhooks.mockResolvedValue({ items: [HOOK] });
    m.testHook.mockResolvedValue({ ...HOOK, last_status_code: 204 });
    renderAt(<Webhooks />, 'webhooks');
    await userEvent.click(await screen.findByRole('button', { name: /Send a test event to/ }));
    expect(await screen.findByText(/it answered HTTP 204/)).toBeInTheDocument();
  });

  it('Send test explains a failure in words', async () => {
    m.webhooks.mockResolvedValue({ items: [HOOK] });
    m.testHook.mockResolvedValue({
      ...HOOK,
      last_status_code: 503,
      last_error: 'HTTP 503',
      last_error_code: 'webhook_http_error',
      last_error_params: { status: 503 },
    });
    renderAt(<Webhooks />, 'webhooks');
    await userEvent.click(await screen.findByRole('button', { name: /Send a test event to/ }));
    expect(await screen.findByText(/but it failed\. The receiving server answered HTTP 503/)).toBeInTheDocument();
  });

  it('delete uses a dialog, not window.confirm', async () => {
    m.webhooks.mockResolvedValue({ items: [HOOK] });
    m.removeHook.mockResolvedValue(undefined);
    renderAt(<Webhooks />, 'webhooks');
    await userEvent.click(await screen.findByRole('button', { name: /Delete https:\/\/hooks/ }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(m.removeHook).toHaveBeenCalled());
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it('a member (not admin) cannot manage webhooks', async () => {
    useAuthStore.setState({ user: { id: 'u1', is_superuser: false } as never });
    m.members.mockResolvedValue([{ user_id: 'u1', role: 'member' }]);
    m.webhooks.mockResolvedValue({ items: [HOOK] });
    renderAt(<Webhooks />, 'webhooks');
    await screen.findByText('https://hooks.example.com/a');
    await screen.findByText(/Only workspace admins/);
    expect(screen.queryByRole('button', { name: /Send a test event/ })).not.toBeInTheDocument();
  });
});

describe('Experiment templates', () => {
  it('parseSetupParams accepts only a JSON object', () => {
    expect(parseSetupParams('{"fold": 5}')).toEqual({ fold: 5 });
    for (const bad of ['[1]', 'null', '3', '{oops', '']) expect(parseSetupParams(bad)).toBeNull();
  });

  it('shows a plain message for broken JSON, never the SyntaxError', async () => {
    renderAt(<ExperimentTemplates />, 'templates');
    const box = await screen.findByLabelText(/setup_params/);
    await userEvent.clear(box);
    await userEvent.type(box, 'nope');
    expect(await screen.findByText(/must be a valid JSON object/)).toBeInTheDocument();
    expect(screen.queryByText(/Unexpected token/)).not.toBeInTheDocument();
  });

  it('a list error has a retry; delete is a dialog', async () => {
    m.templates.mockRejectedValueOnce(new Error('x')).mockResolvedValue({
      items: [{ id: 't1', name: 'quick', task: 'classification', description: null, setup_params: {} }],
    });
    m.removeTemplate.mockResolvedValue(undefined);
    renderAt(<ExperimentTemplates />, 'templates');
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    await userEvent.click(await screen.findByRole('button', { name: /Delete template quick/ }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(m.removeTemplate).toHaveBeenCalled());
    expect(confirmSpy).not.toHaveBeenCalled();
  });
});

describe('Git repositories', () => {
  const REPO = {
    id: 'g1',
    workspace_id: 'ws-1',
    url: 'https://github.com/acme/repo.git',
    provider: 'github',
    enabled: true,
    auto_publish: false,
    last_push_status: 'error',
    default_branch: 'main',
    path_prefix: null,
    project_id: 'p1',
    last_push_at: WHEN,
    last_push_sha: null,
    last_push_error: 'push failed: fatal: nope',
    last_push_error_code: 'git_push_failed',
  };

  it('explains a failed push in words and names the project', async () => {
    m.git.mockResolvedValue([REPO]);
    renderAt(<GitRepositories />, 'git');
    const why = await screen.findByText(/Git could not push to the repository/);
    expect(why).toHaveAttribute('title', 'push failed: fatal: nope');
    expect(await screen.findByText(/project Churn/)).toBeInTheDocument();
  });

  it('unlink asks in a dialog', async () => {
    m.git.mockResolvedValue([REPO]);
    renderAt(<GitRepositories />, 'git');
    await userEvent.click(await screen.findByRole('button', { name: /Unlink https:\/\/github/ }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it('a failing list shows the error with a retry', async () => {
    m.git.mockRejectedValueOnce(new Error('down'));
    renderAt(<GitRepositories />, 'git');
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });
});
