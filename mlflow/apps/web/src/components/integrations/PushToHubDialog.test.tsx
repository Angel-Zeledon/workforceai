import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { PushToHubDialog } from './PushToHubDialog';
import { looksLikeLicenseId, looksLikeOwnerRepo, pushBlockedByLicense } from './integrations.helpers';
import type { RegisteredModelVersion } from '@/api/types';

const m = vi.hoisted(() => ({ push: vi.fn(), conns: vi.fn() }));
vi.mock('@/api/integrations', () => ({ integrationsApi: { hfPushModel: m.push } }));
vi.mock('@/api/endpoints', () => ({ connectionsApi: { list: m.conns } }));

const version = (params: Record<string, unknown> = {}) =>
  ({ id: 'v1', version: 3, params, metrics: {} }) as unknown as RegisteredModelVersion;

function renderDialog(v = version()) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <PushToHubDialog workspaceId="ws-1" version={v} modelName="churn" open onClose={vi.fn()} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.conns.mockResolvedValue([{ id: 'hf1', name: 'my-hf', kind: 'huggingface' }]);
  m.push.mockResolvedValue({ repo_id: 'me/churn', url: 'https://huggingface.co/me/churn', commit: 'c', file: 'm.onnx', bytes: 5, private: true });
});

describe('helpers', () => {
  it('detects blocked licenses and validates ids', () => {
    expect(pushBlockedByLicense({ flavor: 'huggingface', license_class: 'non_commercial' })).toBe(true);
    expect(pushBlockedByLicense({ flavor: 'huggingface', license_class: 'permissive' })).toBe(false);
    expect(pushBlockedByLicense({ flavor: 'sklearn' })).toBe(false);
    expect(pushBlockedByLicense(undefined)).toBe(false);
    expect(looksLikeOwnerRepo('me/churn')).toBe(true);
    expect(looksLikeOwnerRepo('churn')).toBe(false);
    expect(looksLikeLicenseId('apache-2.0')).toBe(true);
    expect(looksLikeLicenseId('Not A License')).toBe(false);
  });
});

describe('PushToHubDialog', () => {
  it('pushes private by default with the typed license', async () => {
    const user = userEvent.setup();
    renderDialog();
    const sel = await screen.findByRole('combobox', { name: /Access token/ });
    await waitFor(() => expect(sel.querySelectorAll('option')).toHaveLength(2));
    await user.selectOptions(sel, 'hf1');
    await user.type(screen.getByLabelText('Repository (owner/name)'), 'me/churn');
    await user.type(screen.getByLabelText('License of the model'), 'apache-2.0');
    await user.click(screen.getByRole('button', { name: 'Push' }));
    await waitFor(() =>
      expect(m.push).toHaveBeenCalledWith('ws-1', {
        connection_id: 'hf1',
        version_id: 'v1',
        repo_id: 'me/churn',
        format: 'onnx',
        license: 'apache-2.0',
        private: true,
      }),
    );
    expect(await screen.findByRole('link', { name: 'me/churn' })).toHaveAttribute('href', 'https://huggingface.co/me/churn');
  });

  it('never allows pushing a version imported under a restrictive license', async () => {
    renderDialog(version({ flavor: 'huggingface', license_class: 'non_commercial' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/cannot be pushed back/i);
    expect(screen.getByRole('button', { name: 'Push' })).toBeDisabled();
  });

  it('shows the server refusal', async () => {
    m.push.mockRejectedValue(new Error('upload refused'));
    const user = userEvent.setup();
    renderDialog();
    const sel = await screen.findByRole('combobox', { name: /Access token/ });
    await waitFor(() => expect(sel.querySelectorAll('option')).toHaveLength(2));
    await user.selectOptions(sel, 'hf1');
    await user.type(screen.getByLabelText('Repository (owner/name)'), 'me/churn');
    await user.type(screen.getByLabelText('License of the model'), 'mit');
    await user.click(screen.getByRole('button', { name: 'Push' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/upload refused/);
  });
});
