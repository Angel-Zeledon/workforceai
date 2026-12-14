import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactElement } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RegisteredModelDetail } from './RegisteredModelDetail';
import { ApprovalsPanel } from './Approvals';

const registry = {
  get: vi.fn(),
  versions: vi.fn(),
  rollback: vi.fn(),
  setStatus: vi.fn(),
  requestPromotion: vi.fn(),
  delete: vi.fn(),
  deploy: vi.fn(),
};
const governance = { list: vi.fn(), approve: vi.fn(), reject: vi.fn(), execute: vi.fn() };
const deployments = { list: vi.fn() };

// INT22: the governance cards and comments (govern2) have their own tests; their API is not mocked here.
vi.mock('@/components/govern2/AliasesCard', () => ({ AliasesCard: () => null }));
vi.mock('@/components/govern2/TransfersCard', () => ({ TransfersCard: () => null }));
vi.mock('@/components/govern2/CiLinksCard', () => ({ CiLinksCard: () => null }));
vi.mock('@/components/CommentsPanel', () => ({ CommentsPanel: () => null }));
vi.mock('@/api/endpoints', () => ({
  registryApi: {
    get: (...a: unknown[]) => registry.get(...a),
    versions: (...a: unknown[]) => registry.versions(...a),
    rollback: (...a: unknown[]) => registry.rollback(...a),
    setStatus: (...a: unknown[]) => registry.setStatus(...a),
    requestPromotion: (...a: unknown[]) => registry.requestPromotion(...a),
    delete: (...a: unknown[]) => registry.delete(...a),
    deploy: (...a: unknown[]) => registry.deploy(...a),
  },
  governanceApi: {
    list: (...a: unknown[]) => governance.list(...a),
    approve: (...a: unknown[]) => governance.approve(...a),
    reject: (...a: unknown[]) => governance.reject(...a),
    execute: (...a: unknown[]) => governance.execute(...a),
  },
  deploymentsApi: { list: (...a: unknown[]) => deployments.list(...a) },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ canWrite: true, isAdmin: true, role: 'admin' }),
}));

const MODEL = {
  id: 'm1',
  workspace_id: 'ws',
  project_id: null,
  name: 'churn',
  description: null,
  current_version_id: 'v-prod',
  current_version: 2,
  tags: [],
  owner_user_id: null,
  created_at: null,
  created_by: 'u',
};
function version(id: string, n: number, status: string) {
  return {
    id,
    registered_model_id: 'm1',
    version: n,
    status,
    metrics: {},
    promoted_by: null,
    promoted_at: null,
    notes: null,
  };
}
function httpError(status: number, code: string) {
  return Object.assign(new Error('x'), {
    isAxiosError: true,
    response: { status, data: { detail: 'server english', code, params: {} } },
  });
}

function renderAt(path: string, route: string, el: ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={route} element={el} />
          <Route path="/workspaces/:wsId/models" element={<p>models list</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const detail = () =>
  renderAt('/workspaces/ws/models/m1', '/workspaces/:wsId/models/:modelId', <RegisteredModelDetail />);

beforeEach(() => {
  vi.clearAllMocks();
  registry.get.mockResolvedValue(MODEL);
  deployments.list.mockResolvedValue([]);
  governance.list.mockResolvedValue([]);
});

describe('RegisteredModelDetail', () => {
  it('asks before rolling back and only then calls the API', async () => {
    registry.versions.mockResolvedValue([version('v-old', 1, 'archived'), version('v-prod', 2, 'staging')]);
    registry.rollback.mockResolvedValue({});
    const user = userEvent.setup();
    detail();
    await screen.findByText('Versions (2)');
    const row = screen.getAllByRole('listitem').find((li) => /archived/.test(li.textContent ?? ''))!;
    await user.click(within(row).getByRole('button', { name: 'More actions' }));
    await user.click(await screen.findByRole('menuitem', { name: 'Roll back to this' }));
    expect(registry.rollback).not.toHaveBeenCalled();
    const dlg = await screen.findByRole('dialog');
    await user.click(within(dlg).getByRole('button', { name: 'Roll back to this' }));
    await waitFor(() => expect(registry.rollback).toHaveBeenCalledWith('m1', 'v-old'));
  });

  it('shows a failed action as an alert', async () => {
    registry.versions.mockResolvedValue([version('v-prod', 2, 'staging')]);
    registry.requestPromotion.mockRejectedValue(httpError(403, 'only_a_workspace_admin_can_move_a'));
    const user = userEvent.setup();
    detail();
    await screen.findByText('Versions (1)');
    await user.click(screen.getAllByRole('button', { name: /Request promote/ })[0]!);
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toMatch(/did not complete/i);
  });

  it('archiving the current version offers to make another one current first', async () => {
    registry.versions.mockResolvedValue([version('v-old', 1, 'staging'), version('v-prod', 2, 'production')]);
    registry.setStatus.mockRejectedValue(
      Object.assign(new Error('x'), {
        isAxiosError: true,
        response: {
          status: 409,
          data: {
            detail: 'server english',
            code: 'current_version_cannot_leave',
            params: { version: 2, suggested_version: 1, suggested_version_id: 'v-old' },
          },
        },
      }),
    );
    registry.rollback.mockResolvedValue({});
    const user = userEvent.setup();
    detail();
    await screen.findByText('Versions (2)');
    const row = screen.getAllByRole('listitem').find((li) => /production/i.test(li.textContent ?? ''))!;
    await user.click(within(row).getByRole('button', { name: 'More actions' }));
    await user.click(await screen.findByRole('menuitem', { name: /archive/i }));
    const dlg = await screen.findByRole('dialog');
    await user.click(within(dlg).getByRole('button', { name: /archive/i }));
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toMatch(/current version/i);
    expect(within(alert).getByRole('button', { name: /no version will be current/i })).toBeInTheDocument();
    await user.click(within(alert).getByRole('button', { name: 'Make version 1 current first' }));
    await waitFor(() => expect(registry.rollback).toHaveBeenCalledWith('m1', 'v-old'));
  });

  it('shows an error with retry when the model is missing', async () => {
    registry.get.mockRejectedValue(httpError(404, 'registered_model_not_found'));
    registry.versions.mockResolvedValue([]);
    detail();
    expect(await screen.findByText('Model not available')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeTruthy();
  });

  it('blocks deleting while a version is in production', async () => {
    registry.versions.mockResolvedValue([version('v-prod', 2, 'production')]);
    const user = userEvent.setup();
    detail();
    await screen.findByText('Versions (1)');
    await user.click(screen.getAllByRole('button', { name: 'More actions' })[0]!);
    await user.click(await screen.findByRole('menuitem', { name: 'Delete model' }));
    const dlg = await screen.findByRole('dialog');
    expect(within(dlg).getByText(/in production/i)).toBeTruthy();
    expect((within(dlg).getByRole('button', { name: 'Delete model' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('deletes after typing the model name, then leaves the page', async () => {
    registry.versions.mockResolvedValue([version('v-old', 1, 'archived')]);
    registry.delete.mockResolvedValue(undefined);
    const user = userEvent.setup();
    detail();
    await screen.findByText('Versions (1)');
    await user.click(screen.getAllByRole('button', { name: 'More actions' })[0]!);
    await user.click(await screen.findByRole('menuitem', { name: 'Delete model' }));
    const dlg = await screen.findByRole('dialog');
    const confirm = within(dlg).getByRole('button', { name: 'Delete model' }) as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    await user.type(within(dlg).getByRole('textbox'), 'churn');
    expect(confirm.disabled).toBe(false);
    await user.click(confirm);
    await waitFor(() => expect(registry.delete).toHaveBeenCalledWith('m1'));
    expect(await screen.findByText('models list')).toBeTruthy();
  });
});

describe('ApprovalsPanel', () => {
  const approval = {
    id: 'a1',
    workspace_id: 'ws',
    target_kind: 'registered_model_version',
    target_id: 'abcdef123456',
    action: 'promote_to_production',
    status: 'pending',
    required_approvals: 1,
    approvals: [],
    request_payload: null,
    requested_by: 'u',
    created_at: null,
    updated_at: null,
  };
  const panel = () => renderAt('/workspaces/ws/x', '/workspaces/:wsId/x', <ApprovalsPanel />);

  it('shows a localized label instead of the raw action, and a failed approve as an alert', async () => {
    governance.list.mockResolvedValue([approval]);
    governance.approve.mockRejectedValue(httpError(409, 'approval_already_decided'));
    const user = userEvent.setup();
    panel();
    const row = await screen.findByRole('button', { name: /Promote to production/ });
    expect(screen.queryByText('promote_to_production')).toBeNull();
    await user.click(row);
    await user.click(await screen.findByRole('button', { name: 'Approve' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/did not complete/i);
  });

  it('asks before rejecting', async () => {
    governance.list.mockResolvedValue([approval]);
    governance.reject.mockResolvedValue({});
    const user = userEvent.setup();
    panel();
    await user.click(await screen.findByRole('button', { name: /Promote to production/ }));
    await user.click(await screen.findByRole('button', { name: 'Reject' }));
    expect(governance.reject).not.toHaveBeenCalled();
    const dlg = await screen.findByRole('dialog');
    await user.click(within(dlg).getByRole('button', { name: 'Reject' }));
    await waitFor(() => expect(governance.reject).toHaveBeenCalledWith('a1', { comment: undefined }));
  });

  it('shows a list error with retry', async () => {
    governance.list.mockRejectedValue(httpError(500, 'x'));
    panel();
    expect(await screen.findByRole('button', { name: 'Retry' })).toBeTruthy();
  });
});
