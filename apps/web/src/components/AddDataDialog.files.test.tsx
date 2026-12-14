import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AddDataDialog } from './AddDataDialog';

const m = vi.hoisted(() => ({ inspectFile: vi.fn(), uploadFile: vi.fn(), dsList: vi.fn(), kinds: vi.fn() }));

vi.mock('@/api/connectorsApi', async (orig) => ({
  ...(await orig<typeof import('@/api/connectorsApi')>()),
  connectorsApi: { inspectFile: m.inspectFile, uploadFile: m.uploadFile, catalog: vi.fn().mockRejectedValue(new Error('x')) },
}));
vi.mock('@/api/endpoints', () => ({
  dataSourcesApi: { list: m.dsList, uploadCsv: vi.fn(), uploadExcel: vi.fn(), uploadParquet: vi.fn(), uploadJson: vi.fn(), inspectExcel: vi.fn() },
  connectionsApi: { kinds: m.kinds, list: vi.fn().mockResolvedValue([]) },
  secretsApi: { list: vi.fn().mockResolvedValue([]) },
}));

function renderDialog() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const onClose = vi.fn();
  render(
    <QueryClientProvider client={qc}>
      <AddDataDialog workspaceId="ws-1" open onClose={onClose} />
    </QueryClientProvider>,
  );
  return onClose;
}

beforeEach(() => {
  vi.clearAllMocks();
  m.dsList.mockResolvedValue([]);
  m.kinds.mockResolvedValue({ kinds: [], catalogue: [] });
  m.inspectFile.mockResolvedValue({
    format: 'tsv',
    detected: { delimiter: '\t', encoding: 'utf-8', decimal: '.', header_row: 1 },
    columns: [{ name: 'a' }],
    sample_rows: [{ a: 'hello' }],
  });
  m.uploadFile.mockResolvedValue({ id: 'ds-1', name: 'x.tsv' });
});

describe('upload of a file with reading settings', () => {
  it('inspects a TSV, shows the preview and sends the chosen settings', async () => {
    const user = userEvent.setup();
    const onClose = renderDialog();
    await user.upload(screen.getByLabelText('Data file'), new File(['a\nhello'], 'x.tsv'));
    expect(await screen.findByText('hello')).toBeInTheDocument();
    expect(m.inspectFile).toHaveBeenCalledWith('ws-1', expect.any(File), {});
    await user.selectOptions(screen.getByLabelText('Decimal mark'), ',');
    await user.click(screen.getByRole('button', { name: 'Upload' }));
    await waitFor(() => expect(m.uploadFile).toHaveBeenCalled());
    expect(m.uploadFile.mock.calls[0][1]).toHaveProperty('name', 'x.tsv');
    expect(m.uploadFile.mock.calls[0][3]).toEqual({ decimal: ',' });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('blocks the upload and says why when the file cannot be read', async () => {
    m.inspectFile.mockRejectedValue(new Error('bad file'));
    const user = userEvent.setup();
    renderDialog();
    await user.upload(screen.getByLabelText('Data file'), new File(['x'], 'x.avro'));
    expect(await screen.findByText(/could not be previewed/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upload' })).toBeDisabled();
  });
});
