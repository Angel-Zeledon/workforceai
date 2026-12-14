import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HuggingFaceImportDialog } from './HuggingFaceImportDialog';
import { isGated, looksLikeRepoId, needsLicenseConfirmation } from './integrations.helpers';

const m = vi.hoisted(() => ({
  preview: vi.fn(),
  importDs: vi.fn(),
  importModel: vi.fn(),
  conns: vi.fn(),
}));

vi.mock('@/api/integrations', () => ({
  integrationsApi: { hfPreview: m.preview, hfImportDataset: m.importDs, hfImportModel: m.importModel },
}));
vi.mock('@/api/endpoints', () => ({ connectionsApi: { list: m.conns } }));

const card = (over: Record<string, unknown> = {}) => ({
  repo_id: 'org/data',
  kind: 'dataset',
  license: ['apache-2.0'],
  license_class: 'permissive',
  gated: false,
  private: false,
  sha: 'abc',
  downloads: 1200,
  likes: 3,
  tags: [],
  configs: [],
  ...over,
});

function renderDialog(onImported = vi.fn(), onClose = vi.fn()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <HuggingFaceImportDialog workspaceId="ws-1" open onClose={onClose} onImported={onImported} />
    </QueryClientProvider>,
  );
  return { onImported, onClose };
}

beforeEach(() => {
  vi.clearAllMocks();
  m.conns.mockResolvedValue([{ id: 'hf1', name: 'my-hf', kind: 'huggingface' }]);
  m.preview.mockResolvedValue(card());
  m.importDs.mockResolvedValue({ id: 'ds1', name: 'org-data' });
});

describe('helpers', () => {
  it('classifies licenses, gating and repo ids', () => {
    expect(needsLicenseConfirmation('permissive')).toBe(false);
    expect(needsLicenseConfirmation('unknown')).toBe(true);
    expect(isGated('manual')).toBe(true);
    expect(isGated(false)).toBe(false);
    expect(looksLikeRepoId('org/data')).toBe(true);
    expect(looksLikeRepoId('imdb')).toBe(true);
    expect(looksLikeRepoId('a b')).toBe(false);
    expect(looksLikeRepoId('')).toBe(false);
  });
});

describe('HuggingFaceImportDialog', () => {
  it('previews a permissive dataset and imports it without asking for confirmation', async () => {
    const user = userEvent.setup();
    const { onImported, onClose } = renderDialog();
    expect(screen.getByRole('button', { name: 'Preview' })).toBeDisabled();
    await user.type(screen.getByLabelText('Repository'), 'org/data');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByTestId('license-class')).toHaveTextContent('Permissive');
    expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() =>
      expect(m.importDs).toHaveBeenCalledWith('ws-1', {
        connection_id: null,
        repo_id: 'org/data',
        name: null,
        accept_license: false,
        config_name: null,
        split: 'train',
      }),
    );
    await waitFor(() => expect(onImported).toHaveBeenCalledWith('org-data', 'dataset'));
    expect(onClose).toHaveBeenCalled();
  });

  it('requires the license confirmation for a non-permissive dataset', async () => {
    m.preview.mockResolvedValue(card({ license: ['cc-by-nc-4.0'], license_class: 'non_commercial' }));
    const user = userEvent.setup();
    renderDialog();
    await user.type(screen.getByLabelText('Repository'), 'org/data');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByTestId('license-class')).toHaveTextContent('Non-commercial');
    const importBtn = screen.getByRole('button', { name: 'Import' });
    expect(importBtn).toBeDisabled();
    await user.click(screen.getByRole('checkbox'));
    expect(importBtn).toBeEnabled();
    await user.click(importBtn);
    await waitFor(() =>
      expect(m.importDs).toHaveBeenCalledWith('ws-1', expect.objectContaining({ accept_license: true })),
    );
  });

  it('shows gating and sends the chosen configuration and token connection', async () => {
    m.preview.mockResolvedValue(card({ gated: 'manual', configs: ['en', 'es'] }));
    const user = userEvent.setup();
    renderDialog();
    const token = await screen.findByRole('combobox', { name: 'Access token' });
    // The connections load after the box renders.
    await waitFor(() => expect(token.querySelector('option[value="hf1"]')).not.toBeNull());
    await user.selectOptions(token, 'hf1');
    await user.type(screen.getByLabelText('Repository'), 'org/data');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText(/Gated/)).toBeInTheDocument();
    await user.selectOptions(screen.getByRole('combobox', { name: 'Configuration' }), 'es');
    await user.click(screen.getByRole('button', { name: 'Import' }));
    await waitFor(() =>
      expect(m.importDs).toHaveBeenCalledWith(
        'ws-1',
        expect.objectContaining({ connection_id: 'hf1', config_name: 'es' }),
      ),
    );
  });

  it('imports a model and reports its version', async () => {
    m.preview.mockResolvedValue(
      card({ kind: 'model', files: [{ name: 'model.safetensors', size: 2048 }, { name: 'config.json', size: 10 }] }),
    );
    m.importModel.mockResolvedValue({
      registered_model_id: 'r1',
      version_id: 'v1',
      version: 1,
      name: 'org-model',
      files: 2,
      bytes: 2058,
      license: ['apache-2.0'],
      license_class: 'permissive',
    });
    const user = userEvent.setup();
    const { onImported } = renderDialog();
    await user.click(screen.getByRole('radio', { name: 'Model' }));
    await user.type(screen.getByLabelText('Repository'), 'org/model');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText(/2 files/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Import' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Imported org-model as version 1');
    expect(onImported).toHaveBeenCalledWith('org-model', 'model');
    expect(m.importModel).toHaveBeenCalledWith('ws-1', expect.not.objectContaining({ split: expect.anything() }));
  });

  it('refuses a model without safe files', async () => {
    m.preview.mockResolvedValue(card({ kind: 'model', files: [] }));
    const user = userEvent.setup();
    renderDialog();
    await user.click(screen.getByRole('radio', { name: 'Model' }));
    await user.type(screen.getByLabelText('Repository'), 'org/model');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByText(/no files that can be imported/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Import' })).toBeDisabled();
  });

  it('shows the server message when the preview fails', async () => {
    m.preview.mockRejectedValue(new Error('repository not found'));
    const user = userEvent.setup();
    renderDialog();
    await user.type(screen.getByLabelText('Repository'), 'org/nope');
    await user.click(screen.getByRole('button', { name: 'Preview' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/repository not found/i);
  });
});
