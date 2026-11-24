import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AUTOSAVE_MS, NotebookEditor } from './NotebookEditor';

vi.setConfig({ testTimeout: 30_000 });

const h = vi.hoisted(() => ({
  get: vi.fn(),
  content: vi.fn(),
  saveContent: vi.fn(),
  dataSample: vi.fn(),
  dsList: vi.fn(),
  config: vi.fn(),
  canEdit: { value: true },
  supported: { value: true },
  opts: { value: null as null | { origin: string; onReady?: () => void } },
  client: {
    hello: vi.fn(),
    load: vi.fn(),
    exportNotebook: vi.fn(),
    addFile: vi.fn(),
    dispose: vi.fn(),
  },
}));

vi.mock('@/api/endpoints', () => ({
  authApi: { config: h.config },
  notebooksApi: {
    get: h.get,
    content: h.content,
    saveContent: h.saveContent,
    dataSample: h.dataSample,
  },
  dataSourcesApi: { list: h.dsList },
}));
vi.mock('@/hooks/useProjectAccess', () => ({
  useProjectAccess: () => ({ canEdit: h.canEdit.value, canManage: false, access: undefined }),
}));
vi.mock('@/notebooks/bridgeClient', async (orig) => ({
  ...(await orig<typeof import('@/notebooks/bridgeClient')>()),
  createBridgeClient: (opts: { origin: string; onReady?: () => void }) => {
    h.opts.value = opts;
    return h.client;
  },
}));
vi.mock('@/notebooks/useNotebookRuntime', async (orig) => ({
  ...(await orig<typeof import('@/notebooks/useNotebookRuntime')>()),
  browserCanRunNotebooks: () => h.supported.value,
}));

const NB_TEXT = '{"cells":[],"nbformat":4,"metadata":{}}';
const CONTENT = { notebook_id: 'n1', content: { cells: [], nbformat: 4 }, sha256: 'sha-1', last_modified_at: null };

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/workspaces/w1/projects/p1/notebooks/n1']}>
        <Routes>
          <Route
            path="/workspaces/:wsId/projects/:projectId/notebooks/:notebookId"
            element={<NotebookEditor />}
          />
          <Route path="/workspaces/:wsId/projects/:projectId/notebooks" element={<p>list page</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function ready() {
  renderPage();
  await waitFor(() => expect(h.opts.value).not.toBeNull());
  await waitFor(() => expect(h.content).toHaveBeenCalled());
  await act(async () => {
    await new Promise((r) => setTimeout(r, 0));
    h.opts.value?.onReady?.();
  });
  await waitFor(() => expect(h.client.load).toHaveBeenCalled());
  await screen.findByRole('button', { name: 'Save' });
}

beforeEach(() => {
  Object.values(h).forEach((v) => {
    if (typeof v === 'function' && 'mockReset' in v) v.mockReset();
  });
  Object.values(h.client).forEach((f) => f.mockReset());
  h.opts.value = null;
  h.canEdit.value = true;
  h.supported.value = true;
  h.config.mockResolvedValue({
    notebook_backend: 'lite',
    notebook_origin: 'https://nb.test',
    notebook_max_bytes: 1000,
  });
  h.get.mockResolvedValue({ id: 'n1', name: 'explore.ipynb' });
  h.content.mockResolvedValue(CONTENT);
  h.client.hello.mockResolvedValue(undefined);
  h.client.load.mockResolvedValue(undefined);
  h.client.addFile.mockResolvedValue(undefined);
  h.client.exportNotebook.mockResolvedValue(NB_TEXT);
  h.dsList.mockResolvedValue([{ id: 'd1', name: 'Sales 2024' }]);
});
afterEach(() => vi.useRealTimers());

describe('NotebookEditor', () => {
  it('embeds the notebook origin in a sandboxed iframe and loads the saved notebook', async () => {
    await ready();
    const frame = screen.getByTitle(/notebook editor|editor de notebook/i);
    expect(frame.getAttribute('src')).toMatch(/^https:\/\/nb\.test\//);
    expect(frame.getAttribute('sandbox')).not.toMatch(/allow-top-navigation/);
    expect(h.opts.value?.origin).toBe('https://nb.test');
    expect(h.client.load).toHaveBeenCalledWith('notebook.ipynb', JSON.stringify(CONTENT.content));
  });

  it('saves with the digest it loaded, and uses the new one next time', async () => {
    await ready();
    h.client.exportNotebook.mockResolvedValue('{"cells":[1],"nbformat":4}');
    h.saveContent.mockResolvedValue({ sha256: 'sha-2', last_modified_at: '2026-01-01T10:00:00Z' });
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(h.saveContent).toHaveBeenCalledWith('n1', { cells: [1], nbformat: 4 }, 'sha-1'),
    );
    h.client.exportNotebook.mockResolvedValue('{"cells":[1,2],"nbformat":4}');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(h.saveContent).toHaveBeenLastCalledWith('n1', expect.anything(), 'sha-2'));
  });

  it('does not save an unchanged notebook', async () => {
    await ready();
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Saved');
    expect(h.saveContent).not.toHaveBeenCalled();
  });

  it('offers a choice on a version conflict and keeps mine against the current digest', async () => {
    await ready();
    h.client.exportNotebook.mockResolvedValue('{"cells":[1],"nbformat":4}');
    h.saveContent.mockRejectedValueOnce({
      isAxiosError: true,
      response: {
        status: 409,
        data: { detail: 'x', code: 'notebook_version_conflict', params: { current_sha256: 'theirs' } },
      },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByRole('dialog');
    h.saveContent.mockResolvedValue({ sha256: 'mine', last_modified_at: null });
    await userEvent.click(screen.getByRole('button', { name: 'Keep my version' }));
    await waitFor(() => expect(h.saveContent).toHaveBeenLastCalledWith('n1', expect.anything(), 'theirs'));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('"Use saved version" reloads the saved notebook into the frame', async () => {
    await ready();
    h.client.exportNotebook.mockResolvedValue('{"cells":[1],"nbformat":4}');
    h.saveContent.mockRejectedValueOnce({
      isAxiosError: true,
      response: { status: 409, data: { detail: 'x', code: 'notebook_version_conflict', params: { current_sha256: 'theirs' } } },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByRole('dialog');
    h.content.mockResolvedValue({ ...CONTENT, content: { cells: [], nbformat: 4, metadata: { v: 2 } }, sha256: 'theirs' });
    h.client.load.mockClear();
    await userEvent.click(screen.getByRole('button', { name: 'Use saved version' }));
    await waitFor(() => expect(h.client.load).toHaveBeenCalledTimes(1));
    expect(h.client.load.mock.calls[0][1]).toContain('"v":2');
  });

  it('autosaves on a timer', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await ready();
    h.client.exportNotebook.mockResolvedValue('{"cells":[7],"nbformat":4}');
    h.saveContent.mockResolvedValue({ sha256: 'sha-2', last_modified_at: null });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(AUTOSAVE_MS + 100);
    });
    await waitFor(() => expect(h.saveContent).toHaveBeenCalled());
  });

  it('is read-only for viewers: no Save, no autosave', async () => {
    h.canEdit.value = false;
    renderPage();
    await waitFor(() => expect(h.opts.value).not.toBeNull());
    await waitFor(() => expect(h.content).toHaveBeenCalled());
    await act(async () => {
      await new Promise((r) => setTimeout(r, 0));
      h.opts.value?.onReady?.();
    });
    await waitFor(() => expect(h.client.load).toHaveBeenCalled());
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
    expect(screen.getByText(/changes you make here are not saved/i)).toBeInTheDocument();
  });

  it('adds the chosen dataset through the bridge', async () => {
    await ready();
    h.dataSample.mockResolvedValue({ bytes: new ArrayBuffer(3), rows: 2, truncated: false });
    await userEvent.click(screen.getByRole('button', { name: 'Add data' }));
    await userEvent.selectOptions(await screen.findByLabelText('Dataset'), 'd1');
    await userEvent.click(screen.getByRole('button', { name: 'Add' }));
    await waitFor(() => expect(h.client.addFile).toHaveBeenCalledWith('Sales_2024.csv', expect.any(ArrayBuffer)));
    expect(await screen.findByText('pd.read_csv("Sales_2024.csv")')).toBeInTheDocument();
  });

  it('downloads the notebook as .ipynb', async () => {
    await ready();
    const createUrl = vi.fn(() => 'blob:x');
    Object.assign(URL, { createObjectURL: createUrl, revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    await userEvent.click(screen.getByRole('button', { name: 'Download .ipynb' }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    click.mockRestore();
  });

  it('says so when the browser cannot run notebooks, without an iframe', async () => {
    h.supported.value = false;
    renderPage();
    expect(await screen.findByText(/cannot run notebooks/i)).toBeInTheDocument();
    expect(document.querySelector('iframe')).toBeNull();
  });

  it('says so when in-browser notebooks are not enabled', async () => {
    h.config.mockResolvedValue({ notebook_backend: 'docker' });
    renderPage();
    expect(await screen.findByText(/not enabled on this server/i)).toBeInTheDocument();
    expect(document.querySelector('iframe')).toBeNull();
  });

  it('shows the loading state until the page is ready', async () => {
    renderPage();
    expect(await screen.findByText('Starting your notebook…')).toBeInTheDocument();
  });
});
