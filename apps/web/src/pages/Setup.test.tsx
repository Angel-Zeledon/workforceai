import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Setup } from './Setup';

// Mock the endpoints module — we test the UI, not axios.
vi.mock('@/api/endpoints', () => ({
  setupApi: {
    status: vi.fn().mockResolvedValue({
      is_bootstrapped: false,
      user_count: 0,
      workspace_count: 0,
    }),
    bootstrap: vi.fn().mockResolvedValue({
      access_token: 'A',
      refresh_token: 'R',
      token_type: 'bearer',
      expires_in: 3600,
    }),
  },
}));

function wrap(children: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/setup']}>
        <Routes>
          <Route path="/setup" element={children} />
          <Route path="/" element={<div>HOME</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe('<Setup>', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders the first-run form', () => {
    render(wrap(<Setup />));
    expect(screen.getByRole('heading', { name: /welcome to mymlflow/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/admin email/i)).toBeInTheDocument();
  });

  it('requires 10 characters and a matching confirmation', async () => {
    const user = userEvent.setup();
    render(wrap(<Setup />));

    const btn = screen.getByRole('button', { name: /create administrator account/i });
    expect(btn).toBeDisabled();

    await user.type(screen.getByLabelText(/admin email/i), 'me@example.com');
    await user.type(screen.getByLabelText('Password'), 'short9999');
    await user.type(screen.getByLabelText('Confirm password'), 'short9999');
    expect(btn).toBeDisabled();

    await user.clear(screen.getByLabelText('Password'));
    await user.clear(screen.getByLabelText('Confirm password'));
    await user.type(screen.getByLabelText('Password'), 'longenough1');
    await user.type(screen.getByLabelText('Confirm password'), 'longenough2');
    expect(screen.getByRole('alert')).toHaveTextContent(/do not match/i);
    expect(btn).toBeDisabled();

    await user.clear(screen.getByLabelText('Confirm password'));
    await user.type(screen.getByLabelText('Confirm password'), 'longenough1');
    expect(btn).toBeEnabled();
  });

  it('blocks passwords over 72 bytes even when under 72 characters', async () => {
    const user = userEvent.setup();
    render(wrap(<Setup />));
    await user.type(screen.getByLabelText(/admin email/i), 'me@example.com');
    const pw = 'é'.repeat(40); // 40 chars, 80 bytes
    await user.type(screen.getByLabelText('Password'), pw);
    await user.type(screen.getByLabelText('Confirm password'), pw);
    expect(screen.getByText(/at most 72 bytes/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /create administrator account/i })).toBeDisabled();
  });

  it('toggles visibility of both password fields', async () => {
    const user = userEvent.setup();
    render(wrap(<Setup />));
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'password');
    await user.click(screen.getAllByRole('button', { name: /show password/i })[0]);
    expect(screen.getByLabelText('Password')).toHaveAttribute('type', 'text');
    expect(screen.getByLabelText('Confirm password')).toHaveAttribute('type', 'text');
  });
});
