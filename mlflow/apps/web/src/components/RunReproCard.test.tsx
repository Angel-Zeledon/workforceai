import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { RunReproCard } from './RunReproCard';

const m = vi.hoisted(() => ({ get: vi.fn(), list: vi.fn(), reproduce: vi.fn(), runCost: vi.fn(), downloadFile: vi.fn() }));

vi.mock('@/api/costs', async (orig) => ({
  ...(await orig<typeof import('@/api/costs')>()),
  downloadFile: m.downloadFile,
  reproApi: {
    get: m.get,
    list: m.list,
    reproduce: m.reproduce,
    environmentUrl: (id: string, f: string) => `/runs/${id}/environment?format=${f}`,
  },
  costsApi: { runCost: m.runCost },
}));

const record = {
  id: 'rec1', scope: 'run', run_id: 'r1', trial_id: null, origin: 'server',
  data_hash: 'ab'.repeat(32), data_hash_source: 'computed', data_version: 3, dataset_id: null, data_source_id: 'ds1',
  data_ref: { kind: 'csv_upload' }, pipeline_spec_id: null, pipeline_spec_version: null, spec_hash: null,
  git_commit: 'c0ffee'.repeat(6) + 'c0ff', git_dirty: true, git_repo: null,
  environment: { env_hash: 'e', python_version: '3.13.1', platform_name: 'linux', engine_versions: { numpy: '2.1.0' }, package_count: 120 },
  image_digest: null, seeds: { 'setup.session_id': 42 }, hardware: { cpu_count: 8, memory_gb: 32, gpu_count: 0 },
  warnings: [], captured_at: '2026-12-09T00:00:00Z',
};
const provenance = {
  run_id: 'r1', recorded: true, run: record, trials: [record], environments_used: 1,
  warnings: [{ code: 'no_seed', severity: 'warning', params: {} }],
};

function renderCard(terminal = true) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <RunReproCard runId="r1" terminal={terminal} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.get.mockResolvedValue(provenance);
  m.list.mockResolvedValue([]);
  m.runCost.mockResolvedValue({ run_id: 'r1', cost: 1.5, currency: 'EUR', cpu_hours: 3, gpu_hours: 0, priced: true });
  m.reproduce.mockResolvedValue({ id: 'rep1', status: 'running' });
});

describe('<RunReproCard>', () => {
  it('shows the data hash, code commit with the dirty flag, environment and seeds', async () => {
    renderCard();
    expect(await screen.findByText('ab'.repeat(32))).toBeInTheDocument();
    expect(screen.getByText('c0ffeec0ffee')).toBeInTheDocument();
    expect(screen.getByText('uncommitted changes')).toBeInTheDocument();
    expect(screen.getByText(/3\.13\.1/)).toBeInTheDocument();
    expect(screen.getByText('session_id=42')).toBeInTheDocument();
    expect(screen.getByText(/1[.,]50 EUR/)).toBeInTheDocument();
  });

  it('says so when a run has no record', async () => {
    m.get.mockResolvedValue({ ...provenance, recorded: false, run: null, trials: [], environments_used: 0, warnings: [] });
    renderCard();
    expect(await screen.findByText(/no reproducibility record/i)).toBeInTheDocument();
  });

  it('reproduces with the chosen tolerance and reports that a run was queued', async () => {
    renderCard();
    await screen.findByText('ab'.repeat(32));
    const tol = screen.getByLabelText('Relative tolerance');
    await userEvent.clear(tol);
    await userEvent.type(tol, '1e-4');
    await userEvent.click(screen.getByRole('button', { name: 'Reproduce run' }));
    await waitFor(() => expect(m.reproduce).toHaveBeenCalled());
    const [runId, body] = m.reproduce.mock.calls[0];
    expect(runId).toBe('r1');
    expect(body.rtol).toBeCloseTo(1e-4);
    expect(body.allow_data_change).toBe(false);
    expect(await screen.findByText(/Reproduction started/)).toBeInTheDocument();
  });

  it('disables Reproduce while the run is still going', async () => {
    renderCard(false);
    await screen.findByText('ab'.repeat(32));
    expect(screen.getByRole('button', { name: 'Reproduce run' })).toBeDisabled();
  });

  it('downloads the environment lock in the chosen format', async () => {
    renderCard();
    await screen.findByText('ab'.repeat(32));
    await userEvent.click(screen.getByRole('button', { name: 'conda environment.yml' }));
    expect(m.downloadFile).toHaveBeenCalledWith('/runs/r1/environment?format=conda', 'environment.yml');
  });

  it('explains a diverged reproduction', async () => {
    m.list.mockResolvedValue([
      {
        id: 'rep1', source_run_id: 'r1', new_run_id: 'r2', status: 'diverged', rtol: 1e-6, atol: 1e-9, created_at: '2026-12-09T00:00:00Z',
        report: { verdict: 'diverged', explanations: ['no_seed'], environment: { same: true, added: [], removed: [], changed: [] } },
      },
    ]);
    renderCard();
    expect(await screen.findByText('Diverged')).toBeInTheDocument();
    expect(screen.getByText('No random seed was set.')).toBeInTheDocument();
    expect(screen.getByText('Same environment')).toBeInTheDocument();
  });

  it('shows the error when the repeat is refused', async () => {
    m.reproduce.mockRejectedValue(new Error('The data no longer matches'));
    renderCard();
    await screen.findByText('ab'.repeat(32));
    await userEvent.click(screen.getByRole('button', { name: 'Reproduce run' }));
    expect(await screen.findByText(/data no longer matches/i)).toBeInTheDocument();
  });
});
