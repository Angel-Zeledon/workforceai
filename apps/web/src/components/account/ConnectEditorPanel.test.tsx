import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ConnectEditorPanel } from './ConnectEditorPanel';
import { editorConfig, mcpUrl, PLACEHOLDER_KEY } from './connectEditor.helpers';

const createMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  apiKeysApi: { create: (body: unknown) => createMock(body) },
  workspacesApi: { list: () => Promise.resolve([{ id: 'w1', name: 'Sales' }]) },
}));

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe('editor config helpers', () => {
  it('builds the hosted URL and the three client setups', () => {
    const url = mcpUrl('https://labs.mymlflow.com/');
    expect(url).toBe('https://labs.mymlflow.com/mcp');
    const claude = editorConfig('claude', url, null);
    expect(claude.file).toBeNull();
    expect(claude.text).toBe(
      `claude mcp add --transport http mlflow-es https://labs.mymlflow.com/mcp --header "Authorization: Bearer ${PLACEHOLDER_KEY}"`,
    );
    const cursor = editorConfig('cursor', url, 'pck_x');
    expect(cursor.file).toBe('.cursor/mcp.json');
    expect(JSON.parse(cursor.text).mcpServers['mlflow-es']).toEqual({
      url,
      headers: { Authorization: 'Bearer pck_x' },
    });
    const vscode = editorConfig('vscode', url, null);
    expect(vscode.file).toBe('.vscode/mcp.json');
    expect(JSON.parse(vscode.text).servers['mlflow-es'].type).toBe('http');
  });
});

describe('<ConnectEditorPanel>', () => {
  it('creates a key with read, write and predict and puts it in the setup', async () => {
    createMock.mockResolvedValue({ id: 'k1', token: 'pck_secret123' });
    const user = userEvent.setup();
    render(wrap(<ConnectEditorPanel />));
    expect(screen.getAllByText(new RegExp(PLACEHOLDER_KEY)).length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: /^create key$/i }));
    await waitFor(() =>
      expect(createMock).toHaveBeenCalledWith(
        expect.objectContaining({ scopes: ['read', 'write', 'predict'] }),
      ),
    );
    expect(await screen.findByText(/pck_secret123/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Cursor' }));
    expect(screen.getByText(/\.cursor\/mcp\.json/)).toBeInTheDocument();
  });

  it('limits the key to a chosen workspace', async () => {
    createMock.mockResolvedValue({ id: 'k2', token: 'pck_ws' });
    const user = userEvent.setup();
    render(wrap(<ConnectEditorPanel />));
    await screen.findByRole('option', { name: 'Sales' });
    await user.selectOptions(screen.getByLabelText(/^workspace/i), 'w1');
    await user.click(screen.getByRole('button', { name: /^create key$/i }));
    await waitFor(() =>
      expect(createMock).toHaveBeenLastCalledWith(expect.objectContaining({ workspace_id: 'w1' })),
    );
  });
});
