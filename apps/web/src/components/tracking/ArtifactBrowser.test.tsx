import type { ComponentProps } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ArtifactBrowser } from './ArtifactBrowser';

const artifacts = vi.fn();
const preview = vi.fn();
const filesUrl = vi.fn();
const fileBlob = vi.fn();
const rawBlob = vi.fn();
const deleteFile = vi.fn();
vi.mock('@/api/tracking', () => ({
  trackingV2Api: {
    artifacts: (...a: unknown[]) => artifacts(...a),
    preview: (...a: unknown[]) => preview(...a),
    filesUrl: (...a: unknown[]) => filesUrl(...a),
    fileBlob: (...a: unknown[]) => fileBlob(...a),
    rawBlob: (...a: unknown[]) => rawBlob(...a),
    deleteFile: (...a: unknown[]) => deleteFile(...a),
  },
}));

const file = (path: string, size = 10) => ({ name: path.split('/').pop()!, path, is_dir: false, size_bytes: size });
const dir = (path: string) => ({ name: path.split('/').pop()!, path, is_dir: true, size_bytes: null });

function renderBrowser(props: Partial<ComponentProps<typeof ArtifactBrowser>> = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ArtifactBrowser runId="r1" canEdit={false} {...props} />
    </QueryClientProvider>,
  );
}

async function previewOf(name: string) {
  const row = (await screen.findByRole('button', { name })).closest('tr')!;
  await userEvent.click(within(row).getByRole('button', { name: 'Preview' }));
}

describe('ArtifactBrowser', () => {
  beforeEach(() => {
    artifacts.mockReset().mockImplementation((_id: string, path: string) =>
      Promise.resolve(
        path === 'plots'
          ? { path, entries: [file('plots/roc.png', 2048)] }
          : {
              path,
              entries: [file('a.txt'), dir('plots'), file('data.csv'), file('conf.json'), file('page.html'), file('w.bin'), file('model.onnx'), file('old.pkl')],
            },
      ),
    );
    preview.mockReset();
    filesUrl.mockReset();
    fileBlob.mockReset();
    rawBlob.mockReset();
    deleteFile.mockReset().mockResolvedValue(undefined);
  });

  it('lists folders first and walks into a folder with a breadcrumb', async () => {
    renderBrowser();
    const names = (await screen.findAllByRole('row')).slice(1).map((r) => r.textContent);
    expect(names[0]).toContain('plots');
    await userEvent.click(screen.getByRole('button', { name: 'Open folder plots' }));
    await waitFor(() => expect(artifacts).toHaveBeenLastCalledWith('r1', 'plots'));
    expect(await screen.findByText('roc.png')).toBeInTheDocument();
    const crumb = screen.getByRole('navigation', { name: 'Folder path' });
    expect(within(crumb).getByText('plots')).toHaveAttribute('aria-current', 'page');
    await userEvent.click(within(crumb).getByRole('button', { name: 'Files' }));
    expect(await screen.findByText('a.txt')).toBeInTheDocument();
  });

  it('previews a CSV as a table', async () => {
    preview.mockResolvedValue({ kind: 'csv', columns: ['x', 'y'], rows: [['1', '2'], ['3', '4']], truncated: true });
    renderBrowser();
    await previewOf('data.csv');
    expect(preview).toHaveBeenCalledWith('r1', 'data.csv');
    const region = await screen.findByRole('region', { name: 'Preview of data.csv' });
    expect(within(region).getByRole('columnheader', { name: 'y' })).toBeInTheDocument();
    expect(within(region).getByRole('cell', { name: '4' })).toBeInTheDocument();
    expect(within(region).getByText(/Only the first part/)).toBeInTheDocument();
  });

  it('previews JSON as a collapsible tree', async () => {
    preview.mockResolvedValue({ kind: 'json', data: { model: { name: 'x', layers: [1, 2] } } });
    renderBrowser();
    await previewOf('conf.json');
    const toggle = await screen.findByRole('button', { name: 'Expand layers' });
    await userEvent.click(toggle);
    expect(screen.getByRole('button', { name: 'Collapse layers' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Collapse model' }));
    expect(screen.queryByRole('button', { name: /layers/ })).not.toBeInTheDocument();
  });

  it('previews text as preformatted text', async () => {
    preview.mockResolvedValue({ kind: 'text', text: 'hello\nworld' });
    const { container } = renderBrowser();
    await previewOf('a.txt');
    await waitFor(() => expect(container.querySelector('pre')?.textContent).toBe('hello\nworld'));
  });

  it('shows HTML in a fully sandboxed frame without a source URL', async () => {
    preview.mockResolvedValue({ kind: 'html', text: '<h1>Report</h1><script>alert(1)</script>' });
    const { container } = renderBrowser();
    await previewOf('page.html');
    const frame = await waitFor(() => {
      const f = container.querySelector('iframe');
      expect(f).not.toBeNull();
      return f!;
    });
    expect(frame.getAttribute('sandbox')).toBe('');
    expect(frame.getAttribute('srcdoc')).toContain('<h1>Report</h1>');
    expect(frame.hasAttribute('src')).toBe(false);
    expect(frame.getAttribute('sandbox')).not.toMatch(/allow-scripts|allow-same-origin/);
  });

  it('draws a confusion matrix grid', async () => {
    preview.mockResolvedValue({ kind: 'confusion_matrix', labels: ['cat', 'dog'], matrix: [[8, 2], [1, 9]] });
    renderBrowser();
    await previewOf('conf.json');
    const cells = await screen.findAllByTestId('cm-cell');
    expect(cells.map((c) => c.textContent)).toEqual(['8', '2', '1', '9']);
    await userEvent.click(screen.getByRole('checkbox', { name: /share of each row/ }));
    expect(screen.getAllByTestId('cm-cell')[0]!.textContent).toBe('80%');
  });

  it('loads an image through the api client (keeps the auth header) and shows it', async () => {
    const create = vi.fn().mockReturnValue('blob:img-1');
    const revoke = vi.fn();
    Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke });
    preview.mockResolvedValue({ kind: 'image', url: '/api/v1/tracking/runs/r1/raw/a.txt' });
    rawBlob.mockResolvedValue(new Blob(['x'], { type: 'image/png' }));
    renderBrowser();
    await previewOf('a.txt');
    const img = await screen.findByRole('img', { name: 'a.txt' });
    expect(img).toHaveAttribute('src', 'blob:img-1');
    expect(rawBlob).toHaveBeenCalledWith('r1', 'a.txt');
  });

  it('only offers a download for binary files', async () => {
    preview.mockResolvedValue({ kind: 'binary', size_bytes: 5 });
    renderBrowser();
    await previewOf('w.bin');
    expect(await screen.findByText(/no preview/)).toBeInTheDocument();
  });

  it('shows why a preview failed', async () => {
    preview.mockRejectedValue(new Error('boom'));
    renderBrowser();
    await previewOf('a.txt');
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });

  it('downloads through a direct URL when the store signs one, else through the api client', async () => {
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    filesUrl.mockResolvedValueOnce({ url: 'https://store.example/a?sig=1', expires_in: 60, direct: true });
    renderBrowser();
    await userEvent.click(await screen.findByRole('button', { name: 'Download a.txt' }));
    await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
    expect(fileBlob).not.toHaveBeenCalled();

    Object.assign(URL, { createObjectURL: vi.fn().mockReturnValue('blob:d'), revokeObjectURL: vi.fn() });
    filesUrl.mockResolvedValueOnce({ url: '/api/v1/x', expires_in: null, direct: false });
    fileBlob.mockResolvedValue(new Blob(['x']));
    await userEvent.click(screen.getByRole('button', { name: 'Download data.csv' }));
    await waitFor(() => expect(fileBlob).toHaveBeenCalledWith('r1', 'data.csv'));
    click.mockRestore();
  });

  it('lets editors delete a file after confirming; viewers never see Delete', async () => {
    const { unmount } = renderBrowser();
    await screen.findByText('a.txt');
    expect(screen.queryByRole('button', { name: /^Delete/ })).not.toBeInTheDocument();
    unmount();

    renderBrowser({ canEdit: true });
    await userEvent.click(await screen.findByRole('button', { name: 'Delete a.txt' }));
    const dialog = await screen.findByRole('dialog');
    expect(deleteFile).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(deleteFile).toHaveBeenCalledWith('r1', 'a.txt'));
  });

  it('keeps the ONNX register button and the pickle note', async () => {
    const onRegister = vi.fn();
    renderBrowser({ canEdit: true, onRegisterOnnx: onRegister });
    await userEvent.click(await screen.findByRole('button', { name: 'Register as model' }));
    expect(onRegister).toHaveBeenCalledWith('model.onnx');
    expect(screen.getByText(/never opens pickle files/)).toBeInTheDocument();
  });

  it('disables ONNX registration with the reason when it is switched off', async () => {
    renderBrowser({ canEdit: true, onRegisterOnnx: vi.fn(), onnxOff: true });
    expect(await screen.findByRole('button', { name: 'Register as model' })).toBeDisabled();
  });

  it('shows an empty state for a run without files', async () => {
    artifacts.mockResolvedValue({ path: '', entries: [] });
    renderBrowser();
    expect(await screen.findByText('No files')).toBeInTheDocument();
  });
});
