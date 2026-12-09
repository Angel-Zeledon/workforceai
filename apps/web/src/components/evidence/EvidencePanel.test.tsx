import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { EvidencePack } from '@/api/types';
import { EvidencePanel } from './EvidencePanel';

const listMock = vi.fn();
const createMock = vi.fn();
const fetchFileMock = vi.fn();
const saveBlobMock = vi.fn();

vi.mock('@/api/endpoints', () => ({
  evidenceApi: {
    list: (...a: unknown[]) => listMock(...a),
    create: (...a: unknown[]) => createMock(...a),
  },
  evidencePaths: { download: (id: string) => `/evidence-packs/${id}/download` },
}));
vi.mock('@/api/downloads', () => ({
  fetchFile: (...a: unknown[]) => fetchFileMock(...a),
  saveBlob: (...a: unknown[]) => saveBlobMock(...a),
}));

const pack = (over: Partial<EvidencePack> = {}): EvidencePack => ({
  id: 'abcdef12-0000-4000-8000-000000000000',
  workspace_id: 'w1',
  deployment_id: 'd-1',
  pipeline_id: null,
  period_start: '2026-09-01T00:00:00Z',
  period_end: '2026-12-01T00:00:00Z',
  lang: 'en',
  status: 'succeeded',
  size_bytes: 4096,
  sha256: 'a'.repeat(64),
  manifest_sha256: 'b'.repeat(64),
  key_id: '0123456789abcdef',
  file_count: 12,
  chain_head: null,
  providers: [
    { provider: 'identity', title: 'Model identity', status: 'ok', note: null, files: 1 },
    { provider: 'fairness', title: 'Fairness', status: 'empty', note: 'no_fairness_analysis', files: 0 },
  ],
  error_code: null,
  requested_by: 'Ana',
  created_at: '2026-12-01T10:00:00Z',
  finished_at: '2026-12-01T10:01:00Z',
  ...over,
});

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <EvidencePanel deploymentId="d-1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listMock.mockResolvedValue([]);
  createMock.mockResolvedValue(pack({ status: 'queued' }));
  fetchFileMock.mockResolvedValue({ blob: new Blob(['zip']) });
});

describe('EvidencePanel', () => {
  it('says it is not a certification and shows the empty state', async () => {
    mount();
    expect(await screen.findByText(/it is not a certification/i)).toBeInTheDocument();
    expect(await screen.findByText(/No packs yet/)).toBeInTheDocument();
  });

  it('generates a pack for the chosen period in the interface language', async () => {
    mount();
    await userEvent.click(await screen.findByRole('button', { name: 'Generate evidence pack' }));
    await waitFor(() => expect(createMock).toHaveBeenCalled());
    const [id, body] = createMock.mock.calls[0];
    expect(id).toBe('d-1');
    expect(body.lang).toBe('en');
    const days = (Date.now() - new Date(body.period_start).getTime()) / 86_400_000;
    expect(Math.round(days)).toBe(90);
  });

  it('lists packs with their facts and downloads a ready one', async () => {
    listMock.mockResolvedValue([pack()]);
    mount();
    expect(await screen.findByText('Ready')).toBeInTheDocument();
    expect(screen.getByText('12 files')).toBeInTheDocument();
    expect(screen.getByText('Key 0123456789abcdef')).toBeInTheDocument();
    expect(screen.getByText('1 parts included, 1 without data, 0 failed')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Download' }));
    await waitFor(() => expect(saveBlobMock).toHaveBeenCalled());
    expect(fetchFileMock.mock.calls[0][0]).toBe('/evidence-packs/abcdef12-0000-4000-8000-000000000000/download');
    expect(saveBlobMock.mock.calls[0][1]).toBe('evidence-pack-abcdef12.zip');
  });

  it('does not offer a second pack while one is being built', async () => {
    listMock.mockResolvedValue([pack({ status: 'running', size_bytes: null, providers: null })]);
    mount();
    expect(await screen.findByText('Building')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Generate evidence pack' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Download' })).not.toBeInTheDocument();
  });

  it('says why a pack failed', async () => {
    listMock.mockResolvedValue([pack({ status: 'failed', error_code: 'evidence_pack_too_large', providers: null })]);
    mount();
    expect(await screen.findByText('Failed')).toBeInTheDocument();
    expect(await screen.findByRole('alert')).toBeInTheDocument();
  });

  it('explains a role that may not read packs instead of an error card', async () => {
    listMock.mockRejectedValue({
      response: { status: 403, data: { code: 'evidence_role_required', detail: 'x' } },
    });
    mount();
    expect(await screen.findByText(/for workspace owners, admins and validators/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Generate evidence pack' })).not.toBeInTheDocument();
  });

  it('sends custom dates', async () => {
    mount();
    await userEvent.selectOptions(await screen.findByLabelText('Period'), 'custom');
    await userEvent.type(screen.getByLabelText('From'), '2026-01-01');
    await userEvent.type(screen.getByLabelText('To'), '2026-03-31');
    await userEvent.click(screen.getByRole('button', { name: 'Generate evidence pack' }));
    await waitFor(() => expect(createMock).toHaveBeenCalled());
    expect(createMock.mock.calls[0][1].period_start).toBe('2026-01-01T00:00:00.000Z');
    expect(createMock.mock.calls[0][1].period_end).toBe('2026-03-31T23:59:59.000Z');
  });
});
