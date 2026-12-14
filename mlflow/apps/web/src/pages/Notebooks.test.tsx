import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HEARTBEAT_MS, Notebooks } from './Notebooks';

vi.setConfig({ testTimeout: 30_000 });

const api = vi.hoisted(() => ({
  forProject: vi.fn(),
  create: vi.fn(),
  delete: vi.fn(),
  startSession: vi.fn(),
  stopSession: vi.fn(),
  heartbeat: vi.fn(),
  canEdit: { value: true },
}));

vi.mock('@/api/endpoints', () => ({
  authApi: { config: () => Promise.resolve({ notebook_backend: 'docker' }) },
  notebooksApi: {
    forProject: api.forProject,
    create: api.create,
    delete: api.delete,
    startSession: api.startSession,
    stopSession: api.stopSession,
    heartbeat: api.heartbeat,
  },
}));
vi.mock('@/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({ canEdit: api.canEdit.value, canManage: false, access: undefined }),
}));

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/projects/p1/notebooks']}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/notebooks" element={<Notebooks />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const NB = { id: 'n1', name: 'explore.ipynb', kernel: 'python3', last_modified_at: null };
const SESSION = { id: 'sess12345678', url: 'http://jupyter.test/lab?token=x', token: 'x' };

beforeEach(() => {
  Object.values(api).forEach((f) => typeof f === 'function' && 'mockReset' in f && f.mockReset());
  api.canEdit.value = true;
  api.forProject.mockResolvedValue([NB]);
  api.stopSession.mockResolvedValue(undefined);
  api.heartbeat.mockResolvedValue({ ok: true, last_active_at: '' });
});
afterEach(() => vi.useRealTimers());

describe('Notebooks', () => {
  it('shows the list error with Retry instead of a blank page', async () => {
    api.forProject.mockRejectedValueOnce(new Error('boom'));
    renderPage();
    expect(await screen.findByText('Could not load the notebooks')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('explore.ipynb')).toBeInTheDocument();
  });

  it('reports a failed Open', async () => {
    api.startSession.mockRejectedValue(new Error('no docker'));
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not open the session: no docker');
    expect(screen.getByRole('button', { name: 'Open' })).toBeEnabled();
  });

  it('reports a failed create inside the dialog', async () => {
    api.create.mockRejectedValue(new Error('quota'));
    renderPage();
    await userEvent.click((await screen.findAllByRole('button', { name: 'New notebook' }))[0]);
    await userEvent.type(screen.getByLabelText('Name'), 'a.ipynb');
    await userEvent.click(screen.getByRole('button', { name: 'Create' }));
    expect(await screen.findByText(/Could not create the notebook: quota/)).toBeInTheDocument();
  });

  it('hides New, Open and Delete from viewers', async () => {
    api.canEdit.value = false;
    renderPage();
    expect(await screen.findByText('explore.ipynb')).toBeInTheDocument();
    expect(screen.getByText(/view-only access/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New notebook' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Open' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Notebook actions' })).toBeNull();
  });

  it('deletes a notebook only after confirming', async () => {
    api.delete.mockResolvedValue(undefined);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Notebook actions' }));
    await userEvent.click(screen.getByRole('menuitem', { name: 'Delete notebook' }));
    expect(api.delete).not.toHaveBeenCalled();
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(api.delete).toHaveBeenCalledWith('n1'));
  });

  it('stops the session when the dialog is closed, and when Stop session is pressed', async () => {
    api.startSession.mockResolvedValue(SESSION);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Stop session' }));
    await waitFor(() => expect(api.stopSession).toHaveBeenCalledWith('sess12345678'));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    api.stopSession.mockClear();
    await userEvent.click(screen.getByRole('button', { name: 'Open' }));
    await screen.findByRole('dialog');
    await userEvent.click(screen.getByRole('button', { name: 'Close dialog' }));
    await waitFor(() => expect(api.stopSession).toHaveBeenCalledTimes(1));
  });

  it('sends a heartbeat while the session is open and none after it closes', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
    api.startSession.mockResolvedValue(SESSION);
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
    const dialog = await screen.findByRole('dialog');
    expect(api.heartbeat).not.toHaveBeenCalled();
    await act(async () => {
      vi.advanceTimersByTime(HEARTBEAT_MS);
    });
    expect(api.heartbeat).toHaveBeenCalledWith('sess12345678');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Stop session' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    api.heartbeat.mockClear();
    await act(async () => {
      vi.advanceTimersByTime(HEARTBEAT_MS * 3);
    });
    expect(api.heartbeat).not.toHaveBeenCalled();
  });

  it('explains an unavailable backend in product language, admin detail behind a disclosure', async () => {
    api.startSession.mockResolvedValue({ ...SESSION, url: 'pycaret://local-notebook' });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'Open' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/cannot open live notebook sessions/)).toBeInTheDocument();
    const details = dialog.querySelector('details') as HTMLDetailsElement;
    expect(details).not.toBeNull();
    expect(details.open).toBe(false);
    expect(details.textContent).toContain('PYCARET_NOTEBOOK_BACKEND=local');
  });
});
