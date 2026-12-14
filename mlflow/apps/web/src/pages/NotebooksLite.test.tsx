import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Notebooks } from './Notebooks';

vi.setConfig({ testTimeout: 30_000 });

const h = vi.hoisted(() => ({
  forProject: vi.fn(),
  create: vi.fn(),
  saveContent: vi.fn(),
  startSession: vi.fn(),
  canEdit: { value: true },
}));

vi.mock('@/api/endpoints', () => ({
  authApi: {
    config: () =>
      Promise.resolve({ notebook_backend: 'lite', notebook_origin: 'https://nb.test' }),
  },
  notebooksApi: {
    forProject: h.forProject,
    create: h.create,
    saveContent: h.saveContent,
    startSession: h.startSession,
    delete: vi.fn(),
    stopSession: vi.fn(),
    heartbeat: vi.fn(),
  },
}));
vi.mock('@/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({ canEdit: h.canEdit.value, canManage: false, access: undefined }),
}));

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/projects/p1/notebooks']}>
        <Routes>
          <Route path="/workspaces/:wsId/projects/:projectId/notebooks" element={<Notebooks />} />
          <Route
            path="/workspaces/:wsId/projects/:projectId/notebooks/:notebookId"
            element={<p>editor page</p>}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  Object.values(h).forEach((f) => typeof f === 'function' && 'mockReset' in f && f.mockReset());
  h.canEdit.value = true;
  h.forProject.mockResolvedValue([
    { id: 'n1', name: 'explore.ipynb', kernel: 'python', last_modified_at: null },
  ]);
});

describe('Notebooks (in-browser backend)', () => {
  it('opens the editor page and never starts a server session', async () => {
    renderPage();
    await screen.findByText('explore.ipynb');
    await waitFor(() => expect(screen.getByText('Python notebooks that run in your browser.')).toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: 'Open' }));
    expect(await screen.findByText('editor page')).toBeInTheDocument();
    expect(h.startSession).not.toHaveBeenCalled();
  });

  it('creates from a template, saves it, and opens it', async () => {
    h.create.mockResolvedValue({ id: 'n2', name: 'mine' });
    h.saveContent.mockResolvedValue({ sha256: 's' });
    renderPage();
    await userEvent.click(await screen.findByRole('button', { name: 'New notebook' }));
    await screen.findByText(/nothing runs on our servers/i);
    await userEvent.type(screen.getByPlaceholderText('exploration.ipynb'), 'mine');
    await userEvent.selectOptions(screen.getByLabelText('Start from'), 'explore');
    expect(screen.queryByLabelText('Kernel')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Create' }));
    expect(await screen.findByText('editor page')).toBeInTheDocument();
    expect(h.create).toHaveBeenCalledWith('p1', { name: 'mine', kernel: 'python' });
    const [id, nb, base] = h.saveContent.mock.calls[0];
    expect(id).toBe('n2');
    expect(base).toBeNull();
    expect((nb as { cells: unknown[] }).cells.length).toBeGreaterThan(2);
  });

  it('lets a viewer open a notebook but not create or delete', async () => {
    h.canEdit.value = false;
    renderPage();
    expect(await screen.findByRole('button', { name: 'Open' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'New notebook' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Notebook actions' })).toBeNull();
  });
});
