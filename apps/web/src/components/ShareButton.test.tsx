import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@/api/endpoints', async (original) => ({
  ...(await original<typeof import('@/api/endpoints')>()),
  sharesApi: {
    preview: vi.fn(),
    create: vi.fn(),
    listForRun: vi.fn(),
    revoke: vi.fn(),
  },
}));

import { sharesApi } from '@/api/endpoints';
import { ShareButton } from '@/components/ShareButton';
import type { ShareLink } from '@/api/types';

const link: ShareLink = {
  id: 'sh1',
  created_at: '2026-11-20T10:00:00Z',
  created_by: 'u1',
  expires_at: null,
  show_column_names: true,
  show_dataset_name: false,
  show_class_labels: false,
  include_all_models: true,
  status: 'ready',
  charts: 4,
  pipeline_name: 'Churn',
};

const preview = {
  pipeline_name: 'Churn',
  task: 'classification',
  steps: ['Fill missing values'],
  models: ['Logistic regression', 'Random forest'],
  recipes: ['Base', 'Acme layoffs plan'],
  metrics: ['Accuracy', 'AUC'],
  charts: [
    { kind: 'confusion_matrix', model: 'Logistic regression' },
    { kind: 'ranking_bars', model: null },
  ],
  dataset: { rows: true, columns: true, target: true, name: null },
  column_names: true,
  class_labels: false,
};

function setup(enabled = true, items: ShareLink[] = [link]) {
  vi.mocked(sharesApi.listForRun).mockResolvedValue({ sharing_enabled: enabled, items });
  vi.mocked(sharesApi.preview).mockResolvedValue(preview);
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
    vi.clearAllMocks();
  });

  it('starts with the privacy defaults, shows what will be public, then creates the link', async () => {
    vi.mocked(sharesApi.create).mockResolvedValue({
      id: 'sh2',
      token: 'tok_abc',
      path: '/s/tok_abc',
      url: 'https://app.example.test/s/tok_abc',
      status: 'rendering',
      expires_at: null,
      show_column_names: true,
      show_dataset_name: false,
      show_class_labels: false,
      include_all_models: false,
    });
    setup();
    const dialog = await open();
    expect(within(dialog).getByRole('switch', { name: 'Show column names' })).toBeChecked();
    expect(within(dialog).getByRole('switch', { name: 'Show class labels' })).not.toBeChecked();
    expect(within(dialog).getByRole('switch', { name: 'Show the dataset name' })).not.toBeChecked();
    expect(within(dialog).getByRole('switch', { name: 'Include charts of every model' })).not.toBeChecked();
    expect(within(dialog).getByLabelText('Link lasts')).toHaveValue('d30');
    expect(within(dialog).queryByRole('button', { name: 'Create link' })).not.toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('button', { name: 'Review what will be public' }));
    expect(await within(dialog).findByText('This will be public')).toBeInTheDocument();
    expect(sharesApi.preview).toHaveBeenCalledWith('run-1', {
      show_column_names: true,
      show_dataset_name: false,
      show_class_labels: false,
      include_all_models: false,
    });
    expect(within(dialog).getByText('Fill missing values')).toBeInTheDocument();
    expect(within(dialog).getByText('Logistic regression, Random forest')).toBeInTheDocument();
    expect(within(dialog).getByText('Confusion matrix (Logistic regression)')).toBeInTheDocument();
    // every free-text name the page will show is listed, recipe names included
    expect(within(dialog).getByText('Recipe names (names you gave them)')).toBeInTheDocument();
    expect(within(dialog).getByText('Base, Acme layoffs plan')).toBeInTheDocument();
    expect(within(dialog).getByText('Churn')).toBeInTheDocument();
    expect(within(dialog).getByText('Models compared')).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole('button', { name: 'Create link' }));
    await waitFor(() => expect(sharesApi.create).toHaveBeenCalled());
    expect(sharesApi.create).toHaveBeenCalledWith('run-1', {
      show_column_names: true,
      show_dataset_name: false,
      show_class_labels: false,
      include_all_models: false,
      expires_in_days: 30,
    });
    expect(await within(dialog).findByDisplayValue('https://app.example.test/s/tok_abc')).toBeInTheDocument();
    expect(within(dialog).getByText(/shown only once/)).toBeInTheDocument();
    expect(within(dialog).getByText(/charts are being prepared/)).toBeInTheDocument();
  });

  it('sends the options that were changed', async () => {
    vi.mocked(sharesApi.create).mockRejectedValue(
      Object.assign(new Error('x'), { response: { status: 409, data: { detail: 'full' } } }),
    );
    setup();
    const dialog = await open();
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Show column names' }));
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Show class labels' }));
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Show the dataset name' }));
    await userEvent.click(within(dialog).getByRole('switch', { name: 'Include charts of every model' }));
    await userEvent.selectOptions(within(dialog).getByLabelText('Link lasts'), 'never');
    await userEvent.click(within(dialog).getByRole('button', { name: 'Review what will be public' }));
    await userEvent.click(await within(dialog).findByRole('button', { name: 'Create link' }));
    await waitFor(() => expect(sharesApi.create).toHaveBeenCalled());
    expect(sharesApi.create).toHaveBeenCalledWith('run-1', {
      show_column_names: false,
      show_dataset_name: true,
      show_class_labels: true,
      include_all_models: true,
      expires_in_days: null,
    });
    expect(await within(dialog).findByRole('alert')).toBeInTheDocument();
  });

  it('goes back from the review to the options', async () => {
    setup();
    const dialog = await open();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Review what will be public' }));
    await userEvent.click(await within(dialog).findByRole('button', { name: 'Back' }));
    expect(within(dialog).getByRole('switch', { name: 'Show column names' })).toBeInTheDocument();
  });

  it('lists the active links and turns one off', async () => {
    vi.mocked(sharesApi.revoke).mockResolvedValue(undefined);
    setup();
    const dialog = await open();
    expect(await within(dialog).findByText('Never expires · column names, all models')).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole('button', { name: /Turn off the link created/ }));
    await waitFor(() => expect(sharesApi.revoke).toHaveBeenCalledWith('sh1'));
    expect(await within(dialog).findByText('Link turned off. It no longer opens.')).toBeInTheDocument();
  });

  it('says when a link is still preparing its charts', async () => {
    setup(true, [{ ...link, status: 'rendering', charts: 0 }]);
    const dialog = await open();
    expect(await within(dialog).findByText(/Preparing charts/)).toBeInTheDocument();
  });

  it('says so and blocks reviewing when the workspace turned sharing off', async () => {
    setup(false, []);
    const dialog = await open();
    expect(await within(dialog).findByText(/Public sharing is turned off/)).toBeInTheDocument();
    expect(within(dialog).getByRole('button', { name: 'Review what will be public' })).toBeDisabled();
    expect(within(dialog).getByText('No public links for this run yet.')).toBeInTheDocument();
  });
});
