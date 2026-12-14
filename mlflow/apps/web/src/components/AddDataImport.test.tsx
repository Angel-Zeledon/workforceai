import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AxiosError } from 'axios';
import { AddDataDialog } from './AddDataDialog';
import type { AddDataTab } from './AddDataDialog';
import { SourceOriginBadge } from './AddDataImport';
import { freeName, syntheticName } from './addData.helpers';

const m = vi.hoisted(() => ({
  fromUrl: vi.fn(),
  gallery: vi.fn(),
  fromGallery: vi.fn(),
  synthetic: vi.fn(),
  dsList: vi.fn(),
  dsetList: vi.fn(),
  dsetRefresh: vi.fn(),
  specCreate: vi.fn(),
}));

vi.mock('@/api/endpoints', () => ({
  dataImportApi: {
    fromUrl: m.fromUrl,
    gallery: m.gallery,
    fromGallery: m.fromGallery,
    synthetic: m.synthetic,
  },
  dataSourcesApi: { list: m.dsList },
  datasetsApi: { list: m.dsetList, refresh: m.dsetRefresh },
  pipelineSpecsApi: { create: m.specCreate },
  connectionsApi: {},
  secretsApi: {},
}));

const GALLERY = [
  {
    id: 'churn_sim',
    task: 'classification',
    target: 'churned',
    title: { en: 'Customer churn (simulated)', es: 'Abandono de clientes (simulado)' },
    description: { en: 'Who will leave?', es: 'Quién se va.' },
    rows: 1500,
    columns: 6,
    origin: 'generated',
    source: 'Generated in this product',
    licence: 'CC0-1.0',
  },
  {
    id: 'sunspots',
    task: 'time_series',
    target: 'sunspots',
    title: { en: 'Sunspots per year', es: 'Manchas solares por año' },
    description: { en: 'A cycle of about 11 years.', es: 'Un ciclo de 11 años.' },
    rows: 309,
    columns: 2,
    origin: 'statsmodels',
    source: 'statsmodels built-in dataset: NOAA',
    licence: 'public-domain',
  },
  {
    id: 'blobs_5',
    task: 'clustering',
    target: null,
    title: { en: 'Five blobs', es: 'Cinco grupos' },
    description: { en: 'Easy clusters.', es: 'Grupos fáciles.' },
    rows: 900,
    columns: 3,
    origin: 'scikit-learn',
    source: 'scikit-learn make_blobs',
    licence: 'BSD-3-Clause',
  },
];

function apiError(status: number, code: string, detail: string) {
  return new AxiosError('request failed', 'ERR_BAD_REQUEST', undefined, undefined, {
    status,
    statusText: '',
    headers: {},
    config: {} as never,
    data: { detail, code, params: {} },
  });
}

function renderDialog(
  tab: AddDataTab,
  extra: { projectId?: string; onPipelineCreated?: (id: string) => void } = {},
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onClose = vi.fn();
  const onAdded = vi.fn();
  render(
    <QueryClientProvider client={qc}>
      <AddDataDialog
        workspaceId="ws-1"
        open
        onClose={onClose}
        initialTab={tab}
        onAdded={onAdded}
        {...extra}
      />
    </QueryClientProvider>,
  );
  return { onClose, onAdded };
}

beforeEach(() => {
  vi.clearAllMocks();
  m.dsList.mockResolvedValue([]);
  m.gallery.mockResolvedValue(GALLERY);
});

describe('tabs', () => {
  it('has one Add data dialog with every way in', () => {
    renderDialog('file');
    const names = screen.getAllByRole('radio').map((r) => r.textContent);
    expect(names).toEqual([
      'Upload a file',
      'From a URL',
      'Sample datasets',
      'Synthetic copy',
      'Connect a database',
      'Hugging Face',
    ]);
  });

  it('opens on the requested tab', async () => {
    renderDialog('samples');
    expect(await screen.findByText('Five blobs')).toBeInTheDocument();
  });
});

describe('From a URL', () => {
  it('fetches the link and reports the new data source', async () => {
    m.fromUrl.mockResolvedValue({ id: 'ds-9', name: 'orders.csv', config: {} });
    const { onAdded, onClose } = renderDialog('url');
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Link to the file'), ' https://example.com/orders.csv ');
    await user.click(screen.getByRole('button', { name: 'Fetch data' }));
    await waitFor(() => expect(m.fromUrl).toHaveBeenCalledTimes(1));
    expect(m.fromUrl.mock.calls[0][0]).toBe('ws-1');
    expect(m.fromUrl.mock.calls[0][1]).toEqual({
      url: 'https://example.com/orders.csv',
      name: undefined,
    });
    await waitFor(() => expect(onAdded).toHaveBeenCalledWith('orders.csv', expect.anything()));
    expect(onClose).toHaveBeenCalled();
  });

  it('refuses a link without http(s) before asking the server', async () => {
    renderDialog('url');
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Link to the file'), 'example.com/a.csv');
    expect(screen.getByText('Start the link with http:// or https://.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Fetch data' })).toBeDisabled();
    expect(m.fromUrl).not.toHaveBeenCalled();
  });

  it('needs a link before the button works', () => {
    renderDialog('url');
    expect(screen.getByRole('button', { name: 'Fetch data' })).toBeDisabled();
  });

  it('shows the server error in plain words and stays open', async () => {
    m.fromUrl.mockRejectedValue(
      apiError(422, 'url_unreachable', 'Could not fetch that address.'),
    );
    const { onClose } = renderDialog('url');
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Link to the file'), 'http://127.0.0.1/a.csv');
    await user.click(screen.getByRole('button', { name: 'Fetch data' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/public web link/i);
    expect(onClose).not.toHaveBeenCalled();
  });

  it('warns about a name that is taken', async () => {
    m.dsList.mockResolvedValue([{ id: 'x', name: 'orders', kind: 'csv_upload', config: {} }]);
    renderDialog('url');
    const user = userEvent.setup();
    await user.type(screen.getByLabelText('Link to the file'), 'https://example.com/a.csv');
    await user.type(screen.getByLabelText('Name (optional)'), 'orders');
    expect(await screen.findByText(/already|taken|exists/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Fetch data' })).toBeDisabled();
  });
});

describe('Sample datasets', () => {
  it('lists the gallery with task, size, target, source and licence', async () => {
    renderDialog('samples');
    const row = (await screen.findByText('Customer churn (simulated)')).closest('li') as HTMLElement;
    expect(within(row).getByText('Classification')).toBeInTheDocument();
    expect(within(row).getByText(/1,500 rows, 6 columns/)).toBeInTheDocument();
    expect(within(row).getByText(/Target: churned/)).toBeInTheDocument();
    expect(within(row).getByText(/Licence: CC0-1.0/)).toBeInTheDocument();
    const blobs = screen.getByText('Five blobs').closest('li') as HTMLElement;
    expect(within(blobs).getByText(/No target needed/)).toBeInTheDocument();
  });

  it('filters by task', async () => {
    renderDialog('samples');
    const user = userEvent.setup();
    await screen.findByText('Five blobs');
    await user.click(screen.getByRole('radio', { name: 'Time series' }));
    expect(screen.getByText('Sunspots per year')).toBeInTheDocument();
    expect(screen.queryByText('Five blobs')).not.toBeInTheDocument();
    await user.click(screen.getByRole('radio', { name: 'Anomaly' }));
    expect(screen.getByText('No sample datasets for this task.')).toBeInTheDocument();
  });

  it('adds a sample with one click', async () => {
    m.fromGallery.mockResolvedValue({
      id: 'ds-1',
      name: 'Five blobs',
      config: {},
      suggested_task: 'clustering',
      suggested_target: null,
    });
    const { onAdded, onClose } = renderDialog('samples');
    const user = userEvent.setup();
    await screen.findByText('Five blobs');
    await user.click(screen.getByRole('button', { name: 'Use the sample dataset Five blobs' }));
    await waitFor(() =>
      expect(m.fromGallery).toHaveBeenCalledWith('ws-1', 'blobs_5', 'Five blobs'),
    );
    await waitFor(() => expect(onAdded).toHaveBeenCalledWith('Five blobs', expect.anything()));
    expect(onClose).toHaveBeenCalled();
  });

  it('picks a free name when the title is already used', async () => {
    m.dsList.mockResolvedValue([{ id: 'x', name: 'Five blobs', kind: 'csv_upload', config: {} }]);
    m.fromGallery.mockResolvedValue({ id: 'd', name: 'Five blobs 2', config: {} });
    renderDialog('samples');
    const user = userEvent.setup();
    await screen.findByText('Five blobs');
    await waitFor(() => expect(m.dsList).toHaveBeenCalled());
    await user.click(screen.getByRole('button', { name: 'Use the sample dataset Five blobs' }));
    await waitFor(() =>
      expect(m.fromGallery).toHaveBeenCalledWith('ws-1', 'blobs_5', 'Five blobs 2'),
    );
  });

  it('creates a pipeline with the suggested task and target when a project is known', async () => {
    m.fromGallery.mockResolvedValue({
      id: 'ds-1',
      name: 'Customer churn (simulated)',
      config: {},
      suggested_task: 'classification',
      suggested_target: 'churned',
    });
    m.dsetList.mockResolvedValueOnce([]).mockResolvedValueOnce([{ id: 'snap-1' }]);
    m.dsetRefresh.mockResolvedValue({ id: 'snap-1' });
    m.specCreate.mockResolvedValue({ id: 'spec-1' });
    const onPipelineCreated = vi.fn();
    const { onAdded } = renderDialog('samples', { projectId: 'p-1', onPipelineCreated });
    const user = userEvent.setup();
    await screen.findByText('Customer churn (simulated)');
    expect(
      screen.getByRole('checkbox', { name: 'Also create a pipeline with the suggested task and target' }),
    ).toBeChecked();
    await user.click(
      screen.getByRole('button', { name: 'Use the sample dataset Customer churn (simulated)' }),
    );
    await waitFor(() => expect(m.specCreate).toHaveBeenCalledTimes(1));
    expect(m.specCreate.mock.calls[0][0]).toBe('p-1');
    expect(m.specCreate.mock.calls[0][1]).toMatchObject({
      task: 'classification',
      target_column: 'churned',
      dataset_id: 'snap-1',
    });
    await waitFor(() => expect(onPipelineCreated).toHaveBeenCalledWith('spec-1'));
    expect(onAdded).not.toHaveBeenCalled();
  });

  it('only adds the data when the pipeline box is unticked', async () => {
    m.fromGallery.mockResolvedValue({ id: 'ds-1', name: 'x', config: {} });
    const { onAdded } = renderDialog('samples', { projectId: 'p-1' });
    const user = userEvent.setup();
    await screen.findByText('Five blobs');
    await user.click(
      screen.getByRole('checkbox', { name: 'Also create a pipeline with the suggested task and target' }),
    );
    await user.click(screen.getByRole('button', { name: 'Use the sample dataset Five blobs' }));
    await waitFor(() => expect(onAdded).toHaveBeenCalled());
    expect(m.specCreate).not.toHaveBeenCalled();
  });

  it('has no pipeline box without a project', async () => {
    renderDialog('samples');
    await screen.findByText('Five blobs');
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
  });
});

describe('Synthetic copy', () => {
  const sources = [
    { id: 'a', name: 'orders', kind: 'csv_upload', config: { rows: 250000 } },
    { id: 'b', name: 'tiny', kind: 'csv_upload', config: { rows: 4 } },
    { id: 'c', name: 'warehouse', kind: 'postgres', config: {} },
  ];

  it('says what to do when there is nothing to copy', async () => {
    renderDialog('synthetic');
    expect(await screen.findByText(/You need a dataset to copy first/)).toBeInTheDocument();
  });

  it('copies a dataset: rows default to the size of the original, capped', async () => {
    m.dsList.mockResolvedValue(sources);
    m.synthetic.mockResolvedValue({ id: 'n', name: 'orders (synthetic)', config: {} });
    const { onAdded } = renderDialog('synthetic');
    const user = userEvent.setup();
    const select = await screen.findByLabelText(/Dataset to copy/);
    await screen.findByRole('option', { name: 'orders' });
    // Only uploaded files can be copied: the database source is not offered.
    expect(within(select).queryByText('warehouse')).not.toBeInTheDocument();
    await user.selectOptions(select, 'a');
    expect(screen.getByLabelText('Rows to generate')).toHaveValue(100000);
    await user.clear(screen.getByLabelText('Rows to generate'));
    await user.type(screen.getByLabelText('Rows to generate'), '500');
    await user.click(screen.getByRole('button', { name: 'Create synthetic copy' }));
    await waitFor(() => expect(m.synthetic).toHaveBeenCalledWith('a', { rows: 500, name: undefined }));
    await waitFor(() => expect(onAdded).toHaveBeenCalledWith('orders (synthetic)', expect.anything()));
  });

  it('shows the label the copy will carry and the privacy note', async () => {
    m.dsList.mockResolvedValue(sources);
    renderDialog('synthetic');
    const user = userEvent.setup();
    const pick = await screen.findByLabelText(/Dataset to copy/);
    await screen.findByRole('option', { name: 'orders' });
    await user.selectOptions(pick, 'a');
    expect(screen.getByPlaceholderText('orders (synthetic)')).toBeInTheDocument();
    expect(screen.getByRole('note')).toHaveTextContent(/not a formal privacy guarantee/);
  });

  it('refuses rows out of range and datasets that are too small', async () => {
    m.dsList.mockResolvedValue(sources);
    renderDialog('synthetic');
    const user = userEvent.setup();
    const select = await screen.findByLabelText(/Dataset to copy/);
    await screen.findByRole('option', { name: 'orders' });
    await user.selectOptions(select, 'a');
    await user.clear(screen.getByLabelText('Rows to generate'));
    await user.type(screen.getByLabelText('Rows to generate'), '5');
    expect(screen.getByRole('button', { name: 'Create synthetic copy' })).toBeDisabled();
    await user.selectOptions(select, 'b');
    expect(screen.getByText(/fewer than 10 rows/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create synthetic copy' })).toBeDisabled();
  });

  it('shows a server error', async () => {
    m.dsList.mockResolvedValue(sources);
    m.synthetic.mockRejectedValue(
      apiError(422, 'synthetic_rows_over_cap', 'A synthetic copy can have at most 100 rows.'),
    );
    renderDialog('synthetic');
    const user = userEvent.setup();
    const pick = await screen.findByLabelText(/Dataset to copy/);
    await screen.findByRole('option', { name: 'orders' });
    await user.selectOptions(pick, 'a');
    await user.click(screen.getByRole('button', { name: 'Create synthetic copy' }));
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });
});

describe('helpers', () => {
  it('freeName finds the first unused name and respects the column length', () => {
    expect(freeName('a', new Set())).toBe('a');
    expect(freeName('a', new Set(['a']))).toBe('a 2');
    expect(freeName('a', new Set(['a', 'a 2']))).toBe('a 3');
    const long = 'x'.repeat(200);
    expect(freeName(long, new Set()).length).toBe(128);
    expect(freeName(long, new Set(['x'.repeat(128)])).length).toBe(128);
  });

  it('syntheticName always says synthetic', () => {
    expect(syntheticName('', 'orders')).toBe('orders (synthetic)');
    expect(syntheticName('demo', 'orders')).toBe('demo (synthetic)');
    expect(syntheticName('my synthetic data', 'orders')).toBe('my synthetic data');
    expect(syntheticName('', 'datos sintéticos')).toBe('datos sintéticos');
    expect(syntheticName('y'.repeat(300), 'o').length).toBeLessThanOrEqual(128);
    expect(syntheticName('y'.repeat(300), 'o')).toMatch(/\(synthetic\)$/);
  });
});

describe('SourceOriginBadge', () => {
  it('marks synthetic and sample sources only', () => {
    const { rerender } = render(<SourceOriginBadge config={{ source: 'synthetic' }} />);
    expect(screen.getByText('Synthetic')).toBeInTheDocument();
    rerender(<SourceOriginBadge config={{ source: 'gallery' }} />);
    expect(screen.getByText('Sample')).toBeInTheDocument();
    rerender(<SourceOriginBadge config={{ source: 'url' }} />);
    expect(screen.queryByText('Synthetic')).not.toBeInTheDocument();
    expect(screen.queryByText('Sample')).not.toBeInTheDocument();
  });
});
