import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  sharesApi: {
    create: vi.fn(),
    listForRun: vi.fn(),
    revoke: vi.fn(),
  },
}));

import { sharesApi } from '@/api/endpoints';
import { ShareButton } from '@/components/ShareButton';

const link = {
  id: 'sh1',
  created_at: '2026-11-20T10:00:00Z',
  created_by: 'u1',
  expires_at: null,
  show_column_names: true,
  show_dataset_name: false,
  include_all_models: true,
  pipeline_name: 'Churn',
};

function setup(enabled = true, items = [link]) {
  vi.mocked(sharesApi.listForRun).mockResolvedValue({ sharing_enabled: enabled, items });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ShareButton runId="run-1" />
    </QueryClientProvider>,
  );
}

async function open() {
  await userEvent.click(screen.getByRole('button', { name: 'Share a public link to these results' }));
  return screen.findByRole('dialog');
}

describe('ShareButton', () => {
  beforeEach(() => {
    vi.mocked(sharesApi.create).mockReset();
    vi.mocked(sharesApi.revoke).mockReset();
  });

  it('starts with the privacy defaults and creates the link', async () => {
    vi.mocked(sharesApi.create).mockResolvedValue({
      id: 'sh2',
      token: 'tok_abc',
      path: '/s/tok_abc',
      expires_at: null,
      show_column_names: true,
      show_dataset_name: false,
      include_all_models: false,
      charts: 3,
    });
    setup();
    const dialog = await open();
    expect(within(dialog).getByRole('switch', { name: 'Show column names' })).toBeChecked();
    expect(within(dialog).getByRole('switch', { name: 'Show the dataset name' })).not.toBeChecked();
    expect(within(dialog).getByRole('switch', { name: 'Include charts of every model' })).not.toBeChecked();
    expect(within(dialog).getByLabelText('Link lasts')).toHaveValue('d30');

    await userEvent.click(within(dialog).getByRole('button', { name: 'Create link' }));
    await waitFor(() => expect(sharesApi.create).toHaveBeenCalled());
    expect(sharesApi.create).toHaveBeenCalledWith('run-1', {
      show_column_names: true,
      show_dataset_name: false,
      include_all_models: false,
      expires_in_days: 30,
    });
    expect(await within(dialog).findByDisplayValue(`${window.location.origin}/s/tok_abc`)).toBeInTheDocument();
    expect(within(dialog).getByText(/shown only once/)).toBeInTheDocument();
    expect(within(dialog).getByText('3 charts included')).toBeInTheDocument();
  });

  it('sends the options that were changed', async () => {
    vi.mocked(sharesApi.create).mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 409, data: { detail: 'full' } } }),
    );
    setup();
    const dialog = await open();
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Show column names' }));
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Show the dataset name' }));
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Include charts of every model' }));
    await userEvent.selectOptions(within(dialog).getByLabelText('Link lasts'), 'never');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create link' }));
    await waitFor(() => expect(sharesApi.create).toHaveBeenCalled());
    expect(sharesApi.create).toHaveBeenCalledWith('run-1', {
      show_column_names: false,
      show_dataset_name: true,
      include_all_models: true,
      expires_in_days: null,
    });
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
  });

  it('lists the active links and turns one off', async () => {
    vi.mocked(sharesApi.revoke).mockResolvedValue(undefined);
    setup();
    const dialog = await open();
    expect(await within(dialog).findByText('Never expires')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: /Turn off the link created/ }));
    await waitFor(() => expect(sharesApi.revoke).toHaveBeenCalledWith('sh1'));
    expect(await within(dialog).findByText('Link turned off. It no longer opens.')).toBeInTheDocument();
  });

  it('says so and blocks creating when the workspace turned sharing off', async () => {
    setup(false, []);
    const dialog = await open();
    expect(await within(dialog).findByText(/Public sharing is turned off/)).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Create link' })).toBeDisabled();
    expect(within(dialog).getByText('No public links for this run yet.')).toBeInTheDocument();
  });
});
