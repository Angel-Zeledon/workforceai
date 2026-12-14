/**
 * No-raw-literal coverage for the automation pages (namespace `automation`):
 * schedules, experiment templates, webhooks, approvals, lineage and Git.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactElement } from 'react';
import { setLanguage } from '@/i18n';
import { useAuthStore } from '@/state/auth';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const m = vi.hoisted(() => ({
  schedules: vi.fn(),
  templates: vi.fn(),
  webhooks: vi.fn(),
  approvals: vi.fn(),
  lineage: vi.fn(),
  git: vi.fn(),
  publish: vi.fn(),
}));

// INT22: govern2 column lineage has its own tests; its API is not mocked here.
vi.mock('@/components/govern2/Govern2Lineage', () => ({ Govern2Lineage: () => null }));
vi.mock('@/api/endpoints', () => ({
  schedulesApi: { list: m.schedules, patch: vi.fn(), remove: vi.fn(), runNow: vi.fn(), create: vi.fn() },
  templatesApi: { list: m.templates, remove: vi.fn(), create: vi.fn() },
  webhooksApi: { list: m.webhooks, patch: vi.fn(), remove: vi.fn(), test: vi.fn(), create: vi.fn() },
  governanceApi: { list: m.approvals, approve: vi.fn(), reject: vi.fn(), execute: vi.fn() },
  gitApi: { list: m.git, delete: vi.fn(), publish: m.publish, patch: vi.fn(), create: vi.fn() },
  projectsApi: { list: vi.fn().mockResolvedValue([{ id: 'p1', name: 'Churn' }]) },
  experimentsApi: { list: vi.fn().mockResolvedValue([{ id: 'e1', name: 'baseline' }]) },
  deploymentsApi: { list: vi.fn().mockResolvedValue([]) },
  dataSourcesApi: { list: vi.fn().mockResolvedValue([]) },
  membersApi: { list: vi.fn().mockResolvedValue([]) },
  secretsApi: { list: vi.fn().mockResolvedValue([{ id: 's1', name: 'gh-pat', kind: 'git_pat' }]) },
}));

vi.mock('@/api/govern2', async (orig) => {
  const real = await orig<typeof import('@/api/govern2')>();
  return {
    ...real,
    govern2Api: {
      ...real.govern2Api,
      lineage: { ...real.govern2Api.lineage, crossWorkspace: vi.fn().mockResolvedValue({ workspace_id: 'ws-1', edges: [] }) },
    },
  };
});

vi.mock('@/api/entities', async (orig) => ({
  ...(await orig<typeof import('@/api/entities')>()),
  entitiesApi: {
    graph: m.lineage,
    lineage: vi.fn().mockResolvedValue({
      root: { kind: 'data_source', id: 'ds1', label: 'orders' },
      entity: { kind: 'data_source', id: 'ds1', label: 'orders', group: 'data', url: null, workspace_id: 'ws-1', project_id: null },
      upstream: {},
      downstream: {},
      impact: { runs: 0, model_versions: 0, models: 0, deployments: 0, live_deployments: 0, predictions: 0, dashboards: 0, reports: 0, agents: 0, queries: 0, notebooks: 0, workflows: 0, features: 0 },
      links: [],
      truncated: false,
    }),
    search: vi.fn().mockResolvedValue({ query: '', results: [], counts: {}, truncated: false, too_short: true }),
    createLink: vi.fn(),
    deleteLink: vi.fn(),
  },
}));

import { Schedules } from './Schedules';
import { ExperimentTemplates } from './ExperimentTemplates';
import { Webhooks } from './Webhooks';
import { ApprovalsPanel } from './Approvals';
import { LineagePanel } from './Lineage';
import { GitRepositories } from './GitRepositories';

const WHEN = '2026-11-01T10:00:00Z';
/** A formatted date/time from `formatDateTime` (data, not copy). */
const DATE = /[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2}\s?[AP]M/;
/** Truncated ids (`abcdef12…`). */
const SHORT_ID = /[0-9a-z]{8}…/;

function renderAt(el: ReactElement, page: string, pseudoMode = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const ui = (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/workspaces/ws-1/${page}`]}>
        <Routes>
          <Route path={`/workspaces/:wsId/${page}`} element={el} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
  return pseudoMode ? renderPseudo(ui) : render(ui);
}

beforeEach(() => {
  useAuthStore.setState({ user: { id: 'u1', is_superuser: true } as never });
  for (const f of [m.schedules, m.templates, m.webhooks]) f.mockResolvedValue({ items: [] });
  for (const f of [m.approvals, m.git]) f.mockResolvedValue([]);
  m.lineage.mockResolvedValue({ root: null, nodes: [], edges: [], truncated: false });
});

describe('automation pages render no raw literals', () => {
  it('schedules, empty', async () => {
    renderAt(<Schedules />, 'schedules');
    await screen.findByText(pseudo('No schedules yet — create one above to start monitoring drift or retraining a model on a cadence.'));
    await screen.findByRole('option', { name: 'Churn / baseline' });
    expectNoRawLiterals(document.body, { allow: ['Churn / baseline'] });
  });

  it('schedules, loaded, with the batch-predict form', async () => {
    m.schedules.mockResolvedValue({
      items: [
        { id: 's1', kind: 'retrain', target_id: 'abcdef1234', schedule: { interval_seconds: 3600 }, enabled: true, last_run_at: WHEN, last_status: 'ok' },
        { id: 's2', kind: 'drift_check', target_id: null, schedule: { cron: '0 * * * *' }, enabled: false, last_run_at: WHEN, last_status: 'error' },
        { id: 's3', kind: 'dataset_refresh', target_id: null, schedule: {}, enabled: true, last_run_at: null, last_status: null },
        { id: 's4', kind: 'pipedag_run', target_id: 'pipe123456', schedule: { interval_seconds: 3600 }, enabled: true, last_run_at: null, last_status: null },
      ],
    });
    renderAt(<Schedules />, 'schedules');
    await screen.findAllByText(pseudo('Every hour')); // two schedules run hourly
    expect(screen.getAllByText(pseudo('Pipeline run (schedule trigger)')).length).toBeGreaterThan(0);
    expect(screen.queryByText(pseudo('Other task'))).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText(pseudo('Kind')), 'batch_predict');
    await screen.findByText(pseudo('Input data source'));
    expectNoRawLiterals(document.body, {
      allow: ['retrain', 'drift_check', 'dataset_refresh', SHORT_ID, DATE, 'Churn / baseline'],
    });
  });

  it('experiment templates, empty and loaded', async () => {
    const { unmount } = renderAt(<ExperimentTemplates />, 'templates');
    await screen.findByText('setup_params');
    expectNoRawLiterals(document.body, { allow: ['setup_params', /\{[\s\S]*\}/] });
    unmount();
    m.templates.mockResolvedValue({
      items: [
        { id: 't1', name: 'quick', task: 'classification', description: 'Fast baseline', setup_params: { fold: 5 } },
        { id: 't2', name: 'bare', task: 'regression', description: null, setup_params: {} },
      ],
    });
    renderAt(<ExperimentTemplates />, 'templates');
    await screen.findByText('quick');
    expect(screen.getByText(pseudo('(empty)'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['quick', 'bare', 'Fast baseline', 'fold', /\{[\s\S]*\}/] });
  });

  it('webhooks, empty and loaded', async () => {
    const { unmount } = renderAt(<Webhooks />, 'webhooks');
    await screen.findByText(pseudo('No webhooks yet — subscribe to platform events to integrate Slack, PagerDuty, or your own service.'));
    expectNoRawLiterals(document.body, { allow: [/[a-z_]+\.[a-z_]+/] });
    unmount();
    m.webhooks.mockResolvedValue({
      items: [
        { id: 'w1', url: 'https://hooks.example.com/a', event_types: ['run.failed'], has_secret: true, enabled: true, last_fired_at: WHEN, last_status_code: 200 },
        { id: 'w2', url: 'https://hooks.example.com/b', event_types: ['drift.alert'], has_secret: false, enabled: false, last_fired_at: null, last_status_code: null },
      ],
    });
    renderAt(<Webhooks />, 'webhooks');
    await screen.findByText('https://hooks.example.com/a');
    expectNoRawLiterals(document.body, {
      allow: [/[a-z_]+\.[a-z_]+/, /https:\/\/hooks\.example\.com\/[ab]/, DATE],
    });
  });

  it('approvals, empty, list and detail', async () => {
    const { unmount } = renderAt(<ApprovalsPanel />, 'approvals');
    await screen.findByText(pseudo('No approvals in this state.'));
    expectNoRawLiterals();
    unmount();
    m.approvals.mockResolvedValue([
      {
        id: 'a1',
        action: 'promote_model',
        status: 'pending',
        target_kind: 'registered_model',
        target_id: '1234abcd5678',
        required_approvals: 2,
        approvals: [{ user_id: 'ann', approved_at: WHEN, comment: 'lgtm' }],
        request_payload: { version: 3 },
      },
    ]);
    renderAt(<ApprovalsPanel />, 'approvals');
    await screen.findByText(pseudo('1 request'));
    await userEvent.click(screen.getAllByText('promote_model')[0]);
    await screen.findByText(pseudo('Signatures'));
    expectNoRawLiterals(document.body, {
      allow: ['promote_model', 'registered_model', '1234abcd5678', /registered_model · [0-9a-z]{8}…/, 'ann ·', '— lgtm'],
    });
  });

  it('lineage, empty and graph', async () => {
    const { unmount } = renderAt(<LineagePanel />, 'lineage');
    await screen.findByText(pseudo('Nothing connected yet'));
    expectNoRawLiterals();
    unmount();
    m.lineage.mockResolvedValue({
      root: null,
      nodes: [
        { kind: 'data_source', id: 'ds1234567890', label: 'orders', group: 'data', url: null },
        { kind: 'experiment', id: 'ex1234567890', label: 'baseline', group: 'ml', url: null },
      ],
      edges: [
        { source: { kind: 'data_source', id: 'ds1234567890' }, target: { kind: 'experiment', id: 'ex1234567890' }, relation: 'trained_on' },
      ],
      truncated: false,
    });
    renderAt(<LineagePanel />, 'lineage');
    await screen.findByText(pseudo('Connections (1)'));
    // Names are data; kinds, relations and groups are catalogue copy (localised).
    expectNoRawLiterals(document.body, { allow: ['orders', 'baseline', /^: (orders|baseline)$/, /^(orders|baseline) \($/] });
    await userEvent.click(screen.getAllByRole('button', { name: /orders/ })[0]!);
    await screen.findByText(pseudo('Selected item'));
    expectNoRawLiterals(document.body, { allow: ['orders', 'baseline', /^: (orders|baseline)$/, /^(orders|baseline) \($/] });
  });

  it('git repositories, empty, loaded, published and the link dialog', async () => {
    const { unmount } = renderAt(<GitRepositories />, 'git');
    await screen.findByText(pseudo('No repositories linked'));
    expectNoRawLiterals();
    unmount();
    m.git.mockResolvedValue([
      {
        id: 'g1',
        url: 'https://github.com/acme/repo.git',
        provider: 'github',
        enabled: true,
        auto_publish: true,
        last_push_status: 'error',
        default_branch: 'main',
        path_prefix: 'ml/',
        project_id: 'proj12345678',
        last_push_at: WHEN,
        last_push_sha: 'abcdef1234567890',
        last_push_error: 'auth failed',
      },
      {
        id: 'g2',
        url: 'https://gitlab.com/acme/other.git',
        provider: 'gitlab',
        enabled: false,
        auto_publish: false,
        last_push_status: 'ok',
        default_branch: 'dev',
        path_prefix: null,
        project_id: null,
        last_push_at: null,
        last_push_sha: null,
        last_push_error: null,
      },
    ]);
    m.publish.mockResolvedValue({ ok: true, sha: 'fedcba9876543210' });
    renderAt(<GitRepositories />, 'git');
    await screen.findByText('https://github.com/acme/repo.git');
    await userEvent.click(screen.getAllByRole('button', { name: pseudo('Publish') })[0]);
    await screen.findByText('fedcba987654…');
    await userEvent.click(screen.getByRole('button', { name: pseudo('Link repository') }));
    await screen.findByRole('option', { name: 'gh-pat' });
    expectNoRawLiterals(document.body, {
      allow: [
        /https:\/\/git(hub|lab)\.com\/acme\/(repo|other)\.git/,
        'github',
        'gitlab',
        'main',
        'dev',
        'auth failed',
        /[0-9a-f]{12}…/,
        'GitHub',
        'GitLab',
        'Gitea',
        'Bitbucket',
        'Churn',
        'gh-pat',
      ],
    });
  });
});

describe('Spanish', () => {
  it('schedules render in Spanish', async () => {
    await act(() => setLanguage('es'));
    renderAt(<Schedules />, 'schedules', false);
    expect(await screen.findByRole('heading', { level: 2, name: 'Programaciones' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Crear programación' })).toBeInTheDocument();
  });
});
