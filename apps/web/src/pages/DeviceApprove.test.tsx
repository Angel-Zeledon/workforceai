import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { DeviceApprove } from './DeviceApprove';

const approve = vi.hoisted(() => vi.fn());
vi.mock('@/api/notebookServers', () => ({ deviceAuthApi: { approve } }));
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

function renderPage(url = '/device') {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={[url]}>
        <DeviceApprove />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => approve.mockReset());

describe('DeviceApprove', () => {
  it('approves the typed code', async () => {
    approve.mockResolvedValue({ status: 'approved', client_name: 'mymlflow-cli' });
    renderPage();
    const approveBtn = screen.getByRole('button', { name: 'Approve' });
    expect(approveBtn).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Code'), 'abcd-efgh');
    await userEvent.click(approveBtn);
    expect(approve).toHaveBeenCalledWith('ABCD-EFGH', true);
    expect(await screen.findByText('mymlflow-cli is signed in. You can close this page.')).toBeInTheDocument();
  });

  it('denies a prefilled code', async () => {
    approve.mockResolvedValue({ status: 'denied', client_name: 'x' });
    renderPage('/device?user_code=wxyz-1234');
    await userEvent.click(screen.getByRole('button', { name: 'Deny' }));
    expect(approve).toHaveBeenCalledWith('WXYZ-1234', false);
    expect(await screen.findByRole('heading', { name: 'Denied' })).toBeInTheDocument();
  });

  it('shows the server error for a bad code', async () => {
    const err = { response: { status: 404, data: { detail: 'x', code: 'device_code_not_found', params: {} } } };
    approve.mockImplementation(() => {
      const p = Promise.reject(err);
      p.catch(() => {}); // the mutation handles it; keep the spy's bookkeeping from reporting it as unhandled
      return p;
    });
    renderPage('/device?user_code=nope');
    await userEvent.click(screen.getByRole('button', { name: 'Approve' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});
