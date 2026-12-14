import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RegistryPanel } from './RegistryPanel';

const getMock = vi.fn();
const setMock = vi.fn();
const removeMock = vi.fn();

vi.mock('@/api/training', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/training')>()),
  trainingRegistryApi: {
    get: (ws: string) => getMock(ws),
    set: (ws: string, body: unknown) => setMock(ws, body),
    remove: (ws: string) => removeMock(ws),
  },
}));

function renderIt(canAdmin: boolean) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <RegistryPanel wsId="ws-1" canAdmin={canAdmin} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  for (const m of [getMock, setMock, removeMock]) m.mockReset();
});

describe('<RegistryPanel>', () => {
  it('lets an admin set the registry for the first time', async () => {
    getMock.mockResolvedValue({ configured: false });
    setMock.mockResolvedValue({ configured: true, url: 'r.example.com/t', username: 'bot', has_password: true });
    renderIt(true);
    expect(await screen.findByText(/No registry is set/)).toBeInTheDocument();
    const save = screen.getByRole('button', { name: 'Save registry' });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/Registry address/), 'r.example.com/t');
    await userEvent.type(screen.getByLabelText('User name'), 'bot');
    await userEvent.type(screen.getByLabelText('Password or token'), 'secret-token');
    await userEvent.click(save);
    await waitFor(() =>
      expect(setMock).toHaveBeenCalledWith('ws-1', { url: 'r.example.com/t', username: 'bot', password: 'secret-token' }),
    );
  });

  it('keeps the stored password when the field is empty and never shows it', async () => {
    getMock.mockResolvedValue({ configured: true, url: 'r.example.com/t', username: 'bot', has_password: true, password_hint: 'wxyz' });
    setMock.mockResolvedValue({ configured: true });
    renderIt(true);
    expect(await screen.findByText(/ends in wxyz/)).toBeInTheDocument();
    await userEvent.clear(screen.getByLabelText('User name'));
    await userEvent.type(screen.getByLabelText('User name'), 'bot2');
    await userEvent.click(screen.getByRole('button', { name: 'Save registry' }));
    await waitFor(() => expect(setMock).toHaveBeenCalledWith('ws-1', { url: 'r.example.com/t', username: 'bot2' }));
  });

  it('is read-only for people who are not admins', async () => {
    getMock.mockResolvedValue({ configured: true, url: 'r.example.com/t', username: 'bot', has_password: true });
    renderIt(false);
    expect(await screen.findByText(/Agents push new images to r.example.com\/t/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save registry' })).not.toBeInTheDocument();
  });
});
