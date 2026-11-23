import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BackupRestoreCard } from './BackupRestoreCard';

const getMock = vi.fn();
const postMock = vi.fn();

vi.mock('@/api/client', () => ({
  api: { get: (...a: unknown[]) => getMock(...a), post: (...a: unknown[]) => postMock(...a) },
  errorMessage: (e: unknown) => (e as Error).message,
}));

function mount() {
  const qc = new QueryClient();
  const clear = vi.spyOn(qc, 'clear');
  render(
    <QueryClientProvider client={qc}>
      <BackupRestoreCard />
    </QueryClientProvider>,
  );
  return { clear };
}

beforeEach(() => {
  vi.clearAllMocks();
  URL.createObjectURL = vi.fn(() => 'blob:x');
  URL.revokeObjectURL = vi.fn();
});

describe('<BackupRestoreCard>', () => {
  it('downloads through the axios client (so an expired token is refreshed)', async () => {
    getMock.mockResolvedValue({ data: new Blob(['x']) });
    mount();
    await userEvent.click(screen.getByRole('button', { name: /download backup/i }));
    await waitFor(() => expect(getMock).toHaveBeenCalledWith('/admin/backup', { responseType: 'blob' }));
    expect(await screen.findByText('Backup downloaded.')).toBeInTheDocument();
  });

  it('restore needs the typed word, then clears caches and asks to reload', async () => {
    postMock.mockResolvedValue({ data: { restored_rows: { users: 2 } } });
    const { clear } = mount();
    const file = new File(['x'], 'b.tar.gz', { type: 'application/gzip' });
    await userEvent.upload(document.querySelector('input[type=file]') as HTMLInputElement, file);
    const go = screen.getByRole('button', { name: /restore and wipe data/i });
    expect(go).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/type restore/i), 'RESTORE');
    await userEvent.click(go);
    await waitFor(() => expect(postMock).toHaveBeenCalled());
    expect(postMock.mock.calls[0][0]).toBe('/admin/restore');
    await waitFor(() => expect(clear).toHaveBeenCalled());
    expect(await screen.findByRole('button', { name: 'Reload' })).toBeInTheDocument();
  });

  it('shows the API error text instead of raw HTTP json', async () => {
    getMock.mockRejectedValue(new Error('No tienes permiso'));
    mount();
    await userEvent.click(screen.getByRole('button', { name: /download backup/i }));
    expect(await screen.findByText('No tienes permiso')).toBeInTheDocument();
  });
});
