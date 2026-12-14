/**
 * No-raw-literal coverage for the model registry pages, the model library
 * section and the comments panel (namespace `models`).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { i18n, setLanguage } from '@/i18n';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

const m = vi.hoisted(() => ({
  modelList: vi.fn(),
  versions: vi.fn(),
  comments: vi.fn(),
  access: vi.fn(),
}));

const MODEL = {
  id: 'm1',
  workspace_id: 'ws-1',
  project_id: null,
  name: 'churn-classifier',
  description: 'Weekly churn scores',
  current_version_id: 'aaaaaaaa1111',
  tags: [],
  owner_user_id: null,
  created_at: '2026-11-01T10:00:00Z',
  created_by: 'u1',
};

const version = (over: Record<string, unknown>) => ({
  id: 'aaaaaaaa1111',
  registered_model_id: 'm1',
  version: 3,
  run_id: null,
  trial_id: null,
  stored_path: '/x',
  sha256: null,
  size_bytes: null,
  params: {},
  metrics: { AUC: 0.91234 },
  status: 'production',
  promoted_by: 'bbbbbbbb2222',
  promoted_at: '2026-11-02T10:00:00Z',
  notes: null,
  created_at: '2026-11-02T10:00:00Z',
  ...over,
});

// INT22: the governance cards and comments (govern2) have their own tests; their API is not mocked here.
vi.mock('@/components/govern2/AliasesCard', () => ({ AliasesCard: () => null }));
vi.mock('@/components/govern2/TransfersCard', () => ({ TransfersCard: () => null }));
vi.mock('@/components/govern2/CiLinksCard', () => ({ CiLinksCard: () => null }));
vi.mock('@/api/endpoints', () => ({
  registryApi: {
    list: () => m.modelList(),
    create: () => Promise.resolve(MODEL),
    get: () => Promise.resolve(MODEL),
    versions: () => m.versions(),
    setStatus: () => Promise.resolve({}),
    rollback: () => Promise.resolve({}),
    requestPromotion: () =>
      Promise.resolve({ id: 'ap1', status: 'approved', required_approvals: 1, approvals: [{}] }),
    deploy: () => Promise.resolve({}),
  },
  governanceApi: { execute: () => Promise.resolve({}), list: () => Promise.resolve([]) },
  workspacesApi: { get: () => Promise.resolve({ id: 'ws-1', name: 'Studio demo' }), list: () => Promise.resolve([]) },
  projectsApi: { get: () => Promise.resolve({ id: 'p1', name: 'Juice demo' }), list: () => Promise.resolve([]) },
  deploymentsApi: {
    list: () =>
      Promise.resolve([
        {
          id: 'd1',
          registered_model_id: 'm1',
          registered_model_version_id: 'aaaaaaaa1111',
          endpoint_slug: 'churn-prod',
          status: 'active',
        },
      ]),
  },
  modelLibraryApi: {
    list: () =>
      Promise.resolve({
        workspace_id: 'ws-1',
        items: [
          { id: 'r1', workspace_id: 'ws-1', task_type: 'classification', model_id: 'rf', name: 'Random Forest Classifier', enabled: true, custom_params: null, created_at: null, updated_at: null },
          { id: 'r2', workspace_id: 'ws-1', task_type: 'classification', model_id: 'lr', name: 'Logistic Regression', enabled: false, custom_params: { C: 1 }, created_at: null, updated_at: null },
        ],
      }),
    patch: () => Promise.resolve({}),
    sync: () => Promise.resolve({}),
  },
  commentsApi: {
    list: () => m.comments(),
    create: () => Promise.resolve({}),
    update: () => Promise.resolve({}),
    remove: () => Promise.resolve({}),
  },
  projectMembersApi: {
    access: () => m.access(),
    list: () => Promise.resolve({ default_role: 'editor', items: [] }),
  },
}));
// Owned by another page group.

import { RegisteredModels } from './RegisteredModels';
import { RegisteredModelDetail } from './RegisteredModelDetail';
import { ModelLibrarySection } from '@/components/ModelLibrarySection';
import { CommentsPanel } from '@/components/CommentsPanel';

const DATE = /^[A-Z][a-z]{2} \d{1,2}, \d{4}(, \d{1,2}:\d{2}\s?[AP]M)?$/;

function at(path: string, route: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return (
      <QueryClientProvider client={qc}>
        <MemoryRouter initialEntries={[path]}>
          <Routes>
            <Route path={route} element={children} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    );
  };
}

beforeEach(() => {
  m.modelList.mockResolvedValue([MODEL]);
  m.versions.mockResolvedValue([
    version({}),
    version({ id: 'cccccccc3333', version: 2, status: 'archived', promoted_at: null, promoted_by: null, notes: 'Trained on Q3 data' }),
    version({ id: 'dddddddd4444', version: 1, status: 'staging', metrics: {} }),
  ]);
  m.comments.mockResolvedValue({
    items: [
      {
        id: 'c1',
        project_id: 'p1',
        target_type: 'experiment',
        target_id: 'e1',
        author: { id: 'u-alice', display_name: 'Alice', email: 'alice@example.com' },
        body: 'Looks good',
        mentions: [],
        created_at: new Date(Date.now() - 5 * 60_000).toISOString(),
        edited_at: new Date().toISOString(),
        can_edit: true,
        can_delete: true,
      },
    ],
  });
  m.access.mockResolvedValue({ project_id: 'p1', workspace_id: 'w1', role: 'editor', can_edit: true, can_manage: false, default_role: 'editor' });
});

afterEach(async () => {
  await act(() => i18n.changeLanguage('en'));
});

describe('no raw literals', () => {
  it('registered models: list and the new-model dialog', async () => {
    renderPseudo(<RegisteredModels />, { wrapper: at('/workspaces/ws-1/models', '/workspaces/:wsId/models') });
    expect(await screen.findByRole('link', { name: 'churn-classifier' })).toBeInTheDocument();
    expect(screen.getByText(pseudo('Current version'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['churn-classifier', 'Weekly churn scores', 'aaaaaaaa…', 'Studio demo', DATE] });
    await userEvent.click(screen.getAllByRole('button', { name: pseudo('New model') })[0]!);
    expect(await screen.findByText(pseudo('New registered model'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['churn-classifier', 'Weekly churn scores', 'aaaaaaaa…', 'Studio demo', DATE] });
  });

  it('registered models: empty state', async () => {
    m.modelList.mockResolvedValue([]);
    renderPseudo(<RegisteredModels />, { wrapper: at('/workspaces/ws-1/models', '/workspaces/:wsId/models') });
    expect(await screen.findByText(pseudo('No registered models yet'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: ['Studio demo'] });
  });

  it('model detail: versions, approval banner and deploy dialog', async () => {
    renderPseudo(<RegisteredModelDetail />, {
      wrapper: at('/workspaces/ws-1/models/m1', '/workspaces/:wsId/models/:modelId'),
    });
    expect(await screen.findByText(pseudo('Versions (3)'))).toBeInTheDocument();
    expect(await screen.findByRole('link', { name: '/churn-prod' })).toBeInTheDocument();
    const allow = [
      'churn-classifier',
      'Weekly churn scores',
      'Studio demo',
      'Trained on Q3 data',
      '/churn-prod',
      /^[a-d]{8}…$/,
      // the model's comments (govern2 CommentsPanel): author, avatar letter, body, timestamps
      'A',
      'Alice',
      'Looks good',
      /^[A-Z][a-z]{2} \d{1,2}, \d{4}, \d{1,2}:\d{2} [AP]M$/,
    ];
    expectNoRawLiterals(document.body, { allow });

    // Header secondary action: request promotion of the staging version.
    await userEvent.click(screen.getByRole('button', { name: pseudo('Request promote') }));
    expect(await screen.findByText(pseudo('Promotion approved'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow });

    await userEvent.click(screen.getAllByRole('button', { name: pseudo('Deploy') })[0]!);
    await userEvent.type(screen.getByLabelText(/Endpoint slug/), 'X');
    expect(screen.getByText(/Invalid/)).toBeInTheDocument();
    expectNoRawLiterals(document.body, { allow: [...allow, '[a-z0-9][a-z0-9-]{1,62}[a-z0-9]'] });
  });

  it('model library section', async () => {
    renderPseudo(<ModelLibrarySection workspaceId="ws-1" />, { wrapper: at('/', '/') });
    expect(await screen.findByText('Random Forest Classifier')).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: ['rf', 'lr', 'Random Forest Classifier', 'Logistic Regression', '{"C":1}', 'compare_models', 'list_models'],
    });
  });

  it('comments panel: thread, composer and delete confirmation', async () => {
    renderPseudo(<CommentsPanel target="experiment" targetId="e1" projectId="p1" />, { wrapper: at('/', '/') });
    expect(await screen.findByText('Alice')).toBeInTheDocument();
    expect(await screen.findByRole('textbox', { name: pseudo('Write a comment') })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: pseudo('Delete comment') }));
    expect(screen.getByText(pseudo('Delete this comment? This cannot be undone.'))).toBeInTheDocument();
    // The comment body is user-authored Markdown; 'A' is the avatar initial.
    expectNoRawLiterals(document.body, { allow: ['Alice', 'A', 'Looks good', DATE] });
  });

  it('comments panel: empty, read-only', async () => {
    m.comments.mockResolvedValue({ items: [] });
    m.access.mockResolvedValue({ project_id: 'p1', workspace_id: 'w1', role: 'viewer', can_edit: false, can_manage: false, default_role: 'editor' });
    renderPseudo(<CommentsPanel target="experiment" targetId="e1" projectId="p1" />, { wrapper: at('/', '/') });
    expect(await screen.findByText(pseudo('No comments yet'))).toBeInTheDocument();
    expect(
      await screen.findByText(pseudo('You have read-only access to this project, so you can read comments but not post.')),
    ).toBeInTheDocument();
    expectNoRawLiterals();
  });
});

describe('Spanish', () => {
  it('the model registry renders in Spanish', async () => {
    await act(() => setLanguage('es'));
    render(<RegisteredModels />, { wrapper: at('/workspaces/ws-1/models', '/workspaces/:wsId/models') });
    expect(await screen.findByRole('heading', { name: 'Modelos guardados' })).toBeInTheDocument();
    expect(await screen.findByText('Versión actual')).toBeInTheDocument();
  });
});
