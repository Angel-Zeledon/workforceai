import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { EvidenceVerifyResult } from '@/api/types';
import { EvidenceVerify } from './EvidenceVerify';

const verifyMock = vi.fn();
vi.mock('@/api/endpoints', () => ({
  evidenceApi: { verify: (...a: unknown[]) => verifyMock(...a) },
}));

const result = (over: Partial<EvidenceVerifyResult> = {}): EvidenceVerifyResult => ({
  status: 'intact',
  reasons: [],
  signature: { present: true, valid: true, key_id: '0123456789abcdef', key_matches_server: true },
  manifest: {
    pack_id: 'abcdef12-0000-4000-8000-000000000000',
    generated_at: '2026-12-01T10:00:00Z',
    deployment_id: 'd-1',
    period: null,
    file_count: 12,
  },
  files: { total: 12, ok: 12, modified: [], missing: [], extra: [] },
  ...over,
});

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <EvidenceVerify />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const zip = () => new File(['PK'], 'pack.zip', { type: 'application/zip' });

beforeEach(() => {
  vi.clearAllMocks();
});

describe('EvidenceVerify', () => {
  it('needs a file before it can verify', async () => {
    mount();
    expect(screen.getByRole('button', { name: 'Verify' })).toBeDisabled();
    await userEvent.upload(screen.getByLabelText(/Evidence pack \(ZIP\)/), zip());
    expect(screen.getByRole('button', { name: 'Verify' })).toBeEnabled();
  });

  it('shows an intact pack', async () => {
    verifyMock.mockResolvedValue(result());
    mount();
    await userEvent.upload(screen.getByLabelText(/Evidence pack \(ZIP\)/), zip());
    await userEvent.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByText('Intact')).toBeInTheDocument();
    expect(screen.getByText('12 of 12 files match')).toBeInTheDocument();
    expect(screen.getByText('It is this server\'s key.')).toBeInTheDocument();
    expect(verifyMock.mock.calls[0][0].name).toBe('pack.zip');
  });

  it('lists the files that changed, went missing or were added', async () => {
    verifyMock.mockResolvedValue(
      result({
        status: 'altered',
        reasons: ['files_modified', 'files_missing', 'files_added'],
        files: {
          total: 12,
          ok: 10,
          modified: ['identity/model_identity.json'],
          missing: ['README.txt'],
          extra: ['notes.txt'],
        },
      }),
    );
    mount();
    await userEvent.upload(screen.getByLabelText(/Evidence pack \(ZIP\)/), zip());
    await userEvent.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByText('Altered')).toBeInTheDocument();
    expect(screen.getByText('identity/model_identity.json')).toBeInTheDocument();
    expect(screen.getByText('README.txt')).toBeInTheDocument();
    expect(screen.getByText('notes.txt')).toBeInTheDocument();
    expect(screen.getByText('At least one file was changed.')).toBeInTheDocument();
  });

  it('warns when the pack was signed with another key', async () => {
    verifyMock.mockResolvedValue(
      result({
        status: 'unverified_key',
        reasons: ['signed_with_another_key'],
        signature: { present: true, valid: true, key_id: 'ffffffffffffffff', key_matches_server: false },
      }),
    );
    mount();
    await userEvent.upload(screen.getByLabelText(/Evidence pack \(ZIP\)/), zip());
    await userEvent.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByText('Signed by another key')).toBeInTheDocument();
    expect(screen.getByText("It is not this server's current key.")).toBeInTheDocument();
  });

  it('reports a file that is not an evidence pack', async () => {
    verifyMock.mockResolvedValue(
      result({
        status: 'invalid',
        reasons: ['not_a_zip'],
        signature: { present: false, valid: false, key_id: null, key_matches_server: null },
        manifest: null,
        files: { total: 0, ok: 0, modified: [], missing: [], extra: [] },
      }),
    );
    mount();
    await userEvent.upload(screen.getByLabelText(/Evidence pack \(ZIP\)/), zip());
    await userEvent.click(screen.getByRole('button', { name: 'Verify' }));
    expect(await screen.findByText('Not an evidence pack')).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText('The file is not a ZIP.')).toBeInTheDocument());
  });
});
