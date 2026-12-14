import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { useAuthStore } from '@/state/auth';
import { expectNoRawLiterals, renderPseudo } from '@/i18n/testing';

const api = vi.hoisted(() => ({
  put: vi.fn(),
  deployments: vi.fn(),
  approvals: vi.fn(),
  runs: vi.fn(),
  workflows: vi.fn(),
  sources: vi.fn(),
  schedules: vi.fn(),
  models: vi.fn(),
  projects: vi.fn(),
  metrics: vi.fn(),
  reports: vi.fn(),
  llm: vi.fn(),
  providers: vi.fn(),
  prompts: vi.fn(),
  rag: vi.fn(),
  guide: vi.fn(),
}));

vi.mock('@/api/uiState', () => ({
  uiStateApi: { list: vi.fn().mockResolvedValue([]), put: api.put, remove: vi.fn() },
}));
vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    workspacesApi: { ...actual.workspacesApi, get: vi.fn().mockResolvedValue({ id: 'w1', name: 'Acme' }) },
    projectsApi: { ...actual.projectsApi, list: api.projects },
    deploymentsApi: { ...actual.deploymentsApi, list: api.deployments },
    governanceApi: { ...actual.governanceApi, list: api.approvals },
    runsApi: { ...actual.runsApi, listForWorkspace: api.runs },
    orchestrationApi: { ...actual.orchestrationApi, list: api.workflows },
    dataSourcesApi: { ...actual.dataSourcesApi, list: api.sources },
    schedulesApi: { ...actual.schedulesApi, list: api.schedules },
    registryApi: { ...actual.registryApi, list: api.models },
  };
});
vi.mock('@/api/metrics', () => ({ metricsApi: { list: api.metrics } }));
vi.mock('@/api/trackingReports', () => ({ trackingReportsApi: { listReports: api.reports } }));
vi.mock('@/api/llmEndpoints', () => ({ llmApi: { endpoints: api.llm, providers: api.providers } }));
vi.mock('@/api/genai', () => ({ genaiApi: { prompts: api.prompts } }));
vi.mock('@/api/ragops', () => ({ ragopsApi: { pipelines: api.rag } }));
vi.mock('@/api/onboardingPersonas', () => ({
  personaOnboardingApi: { get: api.guide, patch: vi.fn(), samplePack: vi.fn() },
}));

import { WorkspaceHome } from './WorkspaceHome';

const NOW = new Date().toISOString();

function Where() {
  const l = useLocation();
  return <output data-testid="where">{`${l.pathname}${l.search}`}</output>;
}

function setup(path: string, state: Record<string, unknown> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  qc.setQueryData(['me', 'ui-state'], state);
  const ui = (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/workspaces/:wsId" element={<WorkspaceHome />} />
          <Route path="*" element={null} />
        </Routes>
        <Where />
      </MemoryRouter>
    </QueryClientProvider>
  );
  return { qc, ui };
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  useAuthStore.setState({ user: { id: 'u1', email: 'a@b.co' } as never });
  api.put.mockImplementation((key: string, value: unknown) => Promise.resolve({ key, value, updated_at: NOW }));
  api.deployments.mockResolvedValue([
    { id: 'd1', endpoint_slug: 'churn-api', status: 'active', last_inference_at: NOW },
    { id: 'd2', endpoint_slug: 'fraud-api', status: 'paused', last_inference_at: null },
  ]);
  api.approvals.mockResolvedValue([{ id: 'a1' }]);
  api.runs.mockResolvedValue({ items: [], total: 0, limit: 6, offset: 0 });
  api.workflows.mockResolvedValue({ items: [{ id: 'o1', name: 'Nightly load', last_run_status: 'failed' }], total: 1 });
  api.sources.mockResolvedValue([{ id: 's1', name: 'Orders', created_at: NOW }]);
  api.schedules.mockResolvedValue({ items: [] });
  api.models.mockResolvedValue([{ id: 'm1', name: 'Churn' }]);
  api.projects.mockResolvedValue([{ id: 'p1', name: 'Churn 2026', workspace_id: 'w1' }]);
  api.metrics.mockResolvedValue({ items: [{ id: 'k1', name: 'Net sales', status: 'approved', approved_version: 2 }] });
  api.reports.mockResolvedValue([]);
  api.llm.mockResolvedValue([{ id: 'l1', name: 'support-bot', primary_model: 'gpt-x' }]);
  api.providers.mockResolvedValue([{ id: 'pv1' }]);
  api.prompts.mockResolvedValue([]);
  api.rag.mockResolvedValue([]);
  // The guided start is optional on Home: by default it is not available.
  api.guide.mockRejectedValue(new Error('offline'));
});

describe('WorkspaceHome', () => {
  it('first visit asks "What do you mostly do?" and saves the choice', async () => {
    const { ui } = setup('/workspaces/w1');
    render(ui);
    const question = await screen.findByRole('region', { name: /What do you mostly do\?/ });
    fireEvent.click(within(question).getByRole('checkbox', { name: /Data analyst/ }));
    fireEvent.click(within(question).getByRole('checkbox', { name: /Data scientist/ }));
    fireEvent.click(within(question).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('ui.persona', { personas: ['da', 'ds'], dismissed: false }));
    // The analyst home (primary) replaces the question.
    expect(await screen.findByRole('heading', { level: 1, name: /Data analyst home/ })).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: /What do you mostly do\?/ })).toBeNull();
  });

  it('"Not now" stores the dismissal and shows the generic home', async () => {
    const { ui } = setup('/workspaces/w1');
    render(ui);
    fireEvent.click(await screen.findByRole('button', { name: 'Not now' }));
    await waitFor(() => expect(api.put).toHaveBeenCalledWith('ui.persona', { personas: [], dismissed: true }));
    expect(await screen.findByRole('heading', { level: 1, name: /^Home/ })).toBeInTheDocument();
  });

  it('MLE home: endpoints with problems first, approvals, attention items and quick actions', async () => {
    const { ui } = setup('/workspaces/w1', { 'ui.persona': { personas: ['mle'] } });
    render(ui);
    expect(await screen.findByRole('heading', { level: 1, name: /ML engineer home/ })).toBeInTheDocument();
    const role = screen.getByRole('region', { name: 'ML engineering' });
    const rows = await within(role).findAllByRole('link', { name: /-api/ });
    expect(rows.map((r) => r.getAttribute('href'))).toEqual(['/deployments/d2', '/deployments/d1']);
    const attention = screen.getByRole('region', { name: 'Needs your attention' });
    expect(await within(attention).findByRole('link', { name: /1 approval request waiting/ })).toHaveAttribute(
      'href',
      '/workspaces/w1/models?tab=approvals',
    );
    expect(within(attention).getByRole('link', { name: /1 workflow failed/ })).toHaveAttribute('href', '/workspaces/w1/orchestration');
    expect(within(attention).getByRole('link', { name: /1 endpoint paused/ })).toBeInTheDocument();
    const quick = screen.getByRole('region', { name: 'Quick actions' });
    expect(within(quick).getByRole('link', { name: /Costs/ })).toHaveAttribute('href', '/workspaces/w1/costs');
  });

  it.each([
    ['de', 'Data engineering', /Nightly load/],
    ['ds', 'Data science', /No runs yet/],
    ['da', 'Data analysis', /Net sales/],
    ['ae', 'AI and agents', /support-bot/],
  ])('%s home shows its own section', async (persona, title, content) => {
    const { ui } = setup('/workspaces/w1', { 'ui.persona': { personas: [persona] } });
    render(ui);
    const role = await screen.findByRole('region', { name: title });
    expect(await within(role).findByText(content)).toBeInTheDocument();
  });

  it('several presets: "View as" switches the role section', async () => {
    const { ui } = setup('/workspaces/w1', { 'ui.persona': { personas: ['da', 'ae'] } });
    render(ui);
    expect(await screen.findByRole('region', { name: 'Data analysis' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /AI \/ agent engineer/ }));
    expect(await screen.findByRole('region', { name: 'AI and agents' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('/workspaces/w1?as=ae');
  });

  it('continue where you left off: recents of this workspace, pin and unpin', async () => {
    const { ui } = setup('/workspaces/w1', {
      'ui.persona': { personas: ['ds'] },
      'ui.recents': {
        items: [
          { path: '/workspaces/w1/datasets/s1', label: 'Orders', kind: 'dataset', ws_id: 'w1', at: NOW },
          { path: '/workspaces/w9/models/m9', label: 'Elsewhere', kind: 'model', ws_id: 'w9', at: NOW },
        ],
      },
    });
    render(ui);
    const card = await screen.findByRole('region', { name: 'Continue where you left off' });
    expect(within(card).getByRole('link', { name: /Orders/ })).toHaveAttribute('href', '/workspaces/w1/datasets/s1');
    expect(within(card).queryByText('Elsewhere')).toBeNull();
    fireEvent.click(within(card).getByRole('button', { name: 'Pin Orders' }));
    await waitFor(() =>
      expect(api.put).toHaveBeenCalledWith('ui.pins', {
        items: [expect.objectContaining({ path: '/workspaces/w1/datasets/s1', label: 'Orders' })],
      }),
    );
    expect(await within(card).findByRole('button', { name: 'Unpin Orders' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('shows the guided start of the person\'s role under its own name, from real progress', async () => {
    api.guide.mockResolvedValue({
      persona: 'de',
      steps: [
        { key: 'source', count: 1, done: true, skipped: false },
        { key: 'check', count: 0, done: false, skipped: false },
        { key: 'transform', count: 0, done: false, skipped: false },
        { key: 'workflow', count: 0, done: false, skipped: false },
        { key: 'schedule', count: 0, done: false, skipped: false },
        { key: 'features', count: 0, done: false, skipped: false },
      ],
      done: 1,
      total: 6,
      complete: false,
      next_step: 'check',
      dismissed: false,
      tours: {},
      sample_pack: null,
      refs: { first_project_id: null, first_pipeline_spec_id: null, succeeded_run_id: null },
    });
    const { ui } = setup('/workspaces/w1', { 'ui.persona': { personas: ['de'] } });
    render(ui);
    const card = await screen.findByRole('region', { name: 'Get started as Data engineer' });
    expect(within(card).getByText('1 of 6 done')).toBeInTheDocument();
    expect(api.guide).toHaveBeenCalledWith('w1', 'de');
  });

  it('forwards the old "New project" link to the Projects page', async () => {
    const { ui } = setup('/workspaces/w1?new=project');
    render(ui);
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/workspaces/w1/projects?new=project'));
  });

  it('renders no raw literals', async () => {
    const { ui } = setup('/workspaces/w1', { 'ui.persona': { personas: ['mle'] } });
    renderPseudo(ui);
    await screen.findAllByRole('link', { name: /-api/ });
    expectNoRawLiterals(document.body, { allow: ['churn-api', 'fraud-api', 'Churn 2026', 'Acme', '1', /\/workspaces\/.*/] });
  });
});
