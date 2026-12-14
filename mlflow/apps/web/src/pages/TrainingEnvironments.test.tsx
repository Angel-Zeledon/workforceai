import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { trainingEnvironment } from '@/pages/__fixtures__/training';
import { expectNoRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';
import { TrainingEnvironments } from './TrainingEnvironments';

const listMock = vi.fn();
const createMock = vi.fn();
const archiveMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingEnvironmentsApi: {
    list: (ws: string, archived: boolean) => listMock(ws, archived),
    create: (ws: string, body: unknown) => createMock(ws, body),
    archive: (id: string) => archiveMock(id),
  },
  trainingRegistryApi: { get: async () => ({ configured: false }), set: vi.fn(), remove: vi.fn() },
}));
vi.mock('@/hooks/useWorkspaceAccess', () => ({
  useWorkspaceAccess: () => ({ role: 'admin', isLoading: false, isAdmin: true, canWrite: true }),
}));

const ENVS = [
  trainingEnvironment({ id: 'e1', name: 'pytorch', version: 1, created_at: '2026-12-01T10:00:00Z' }),
  trainingEnvironment({
    id: 'e2',
    name: 'pytorch',
    version: 2,
    gpu: true,
    spec: 'torch==2.4.0',
    jobs_using: 3,
    created_at: '2026-12-05T10:00:00Z',
  }),
  trainingEnvironment({
    id: 'e3',
    name: 'base-image',
    version: 1,
    kind: 'image',
    python_version: null,
    spec: 'nvcr.io/nvidia/pytorch:24.05-py3',
    created_at: '2026-12-03T10:00:00Z',
  }),
];

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/ws-1/settings/environments']}>
        <Routes>
          <Route path="/workspaces/:wsId/settings/environments" element={children} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

beforeEach(() => {
  for (const m of [listMock, createMock, archiveMock]) m.mockReset();
  listMock.mockResolvedValue(ENVS);
});

describe('<TrainingEnvironments>', () => {
  it('groups versions by name, newest first, with kind, GPU and the spec on demand', async () => {
    const user = userEvent.setup();
    render(<TrainingEnvironments />, { wrapper });
    const torch = await screen.findByRole('article', { name: 'pytorch' });
    expect(within(torch).getByText('2 versions')).toBeInTheDocument();
    const versions = within(torch).getAllByRole('button', { name: /^Show the spec of v/ });
    expect(versions.map((b) => b.textContent)).toEqual(['v2', 'v1']);
    expect(within(torch).getByText('GPU')).toBeInTheDocument();
    expect(within(torch).getByText('Used by 3 jobs')).toBeInTheDocument();
    await user.click(versions[0]!);
    expect(within(torch).getByText('torch==2.4.0')).toBeInTheDocument();
    const image = screen.getByRole('article', { name: 'base-image' });
    expect(within(image).getByText('Container image')).toBeInTheDocument();
    expect(listMock).toHaveBeenCalledWith('ws-1', false);
  });

  it('saves a new version and says when the spec was already saved', async () => {
    createMock.mockResolvedValueOnce(trainingEnvironment({ id: 'e9', name: 'cuda', version: 1 }));
    const user = userEvent.setup();
    render(<TrainingEnvironments />, { wrapper });
    await screen.findByRole('article', { name: 'pytorch' });
    await user.click(screen.getAllByRole('button', { name: 'New version' })[0]!);
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    expect(screen.getByText('Give the environment a name.')).toBeInTheDocument();
    expect(screen.getByText('Fill in the packages or the image.')).toBeInTheDocument();
    expect(createMock).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText('Name'), 'cuda');
    await user.type(screen.getByLabelText('requirements.txt'), 'torch==2.4.0');
    await user.type(screen.getByLabelText('Python version (optional)'), '3.11');
    await user.click(screen.getByRole('checkbox', { name: 'Needs a GPU' }));
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith('ws-1', {
        name: 'cuda',
        kind: 'pip',
        spec: 'torch==2.4.0',
        python_version: '3.11',
        gpu: true,
        description: undefined,
      }),
    );
    expect(await screen.findByText('Saved cuda v1.')).toBeInTheDocument();

    // The same spec again under an existing name: the server returns that version.
    createMock.mockResolvedValueOnce(ENVS[1]);
    await user.click(within(screen.getByRole('article', { name: 'pytorch' })).getByRole('button', { name: 'New version' }));
    expect(screen.getByLabelText('Name')).toHaveValue('pytorch');
    await user.selectOptions(screen.getByLabelText('Kind'), 'image');
    await user.type(screen.getByLabelText('Image'), 'nvcr.io/nvidia/pytorch:24.05-py3');
    await user.click(screen.getByRole('button', { name: 'Save version' }));
    expect(await screen.findByText('Same as version 2: no new version was made.')).toBeInTheDocument();
  });

  it('archives a version after confirming', async () => {
    archiveMock.mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<TrainingEnvironments />, { wrapper });
    const torch = await screen.findByRole('article', { name: 'pytorch' });
    await user.click(within(torch).getAllByRole('button', { name: 'Archive' })[0]!);
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('pytorch v2 can no longer be picked for new jobs.');
    await user.click(within(dialog).getByRole('button', { name: 'Archive' }));
    await waitFor(() => expect(archiveMock).toHaveBeenCalledWith('e2'));
    await user.click(screen.getByRole('checkbox', { name: 'Show archived versions' }));
    await waitFor(() => expect(listMock).toHaveBeenCalledWith('ws-1', true));
  });

  it('renders every string through the catalogue', async () => {
    renderPseudo(<TrainingEnvironments />, { wrapper });
    expect(await screen.findByText(pseudo('Container image'))).toBeInTheDocument();
    expectNoRawLiterals(document.body, {
      allow: ['pytorch', 'base-image', /[A-Z][a-z]{2} \d{1,2}, \d{4}/],
    });
  });
});
