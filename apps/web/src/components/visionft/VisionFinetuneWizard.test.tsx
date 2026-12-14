import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import type { VisionCatalog } from '@/api/modelBreadth';
import { VisionFinetuneWizard } from './VisionFinetuneWizard';
import { INITIAL, buildBody, stepProblem } from './visionft.helpers';

const catalog: VisionCatalog = {
  items: [
    { slug: 'cls-a', task: 'classification', name: 'ResNet A', license: 'apache-2.0', weights_license: 'apache-2.0', commercial_use: 'yes', requires_ack: false, license_url: 'https://example.org/a', params_m: 25.6, vram_gb: 4 },
    { slug: 'cls-b', task: 'classification', name: 'Model B', license: 'mit', weights_license: 'none, check terms', commercial_use: 'conditions', requires_ack: true, license_url: 'https://example.org/b' },
    { slug: 'det-a', task: 'detection', name: 'Detector A', license: 'apache-2.0', weights_license: 'apache-2.0', commercial_use: 'yes', requires_ack: false, license_url: 'https://example.org/c' },
  ],
  checked_at: '2026-12-09',
  hyperparameters: {
    classification: { epochs: { default: 5, min: 1, max: 50 }, learning_rate: { default: 0.00005, min: 0.000001, max: 0.1 } },
    detection: { epochs: { default: 10, min: 1, max: 100 } },
  },
  max_active: 2,
};

const start = vi.fn(async (..._a: unknown[]) => ({ id: 'f1', name: 'cats', training_job_id: 'tj1', status: 'queued' }));
const upload = vi.fn(async (..._a: unknown[]) => ({ id: 'b1', filename: 'cats.zip', size_bytes: 2048, sha256: 'x', file_count: 3, created_at: '' }));
vi.mock('@/api/modelBreadth', () => ({
  modelBreadthApi: {
    visionCatalog: async () => catalog,
    finetunes: async () => [],
    startFinetune: (...a: unknown[]) => start(...a),
  },
}));
vi.mock('@/api/endpoints', () => ({
  computeAgentsApi: { list: async () => [{ id: 'a1', name: 'gpu-box', status: 'online' }] },
  projectsApi: { list: async () => [{ id: 'p1', name: 'Vision' }] },
}));
vi.mock('@/api/training', () => ({
  MAX_CODE_BUNDLE_BYTES: 200 * 1024 * 1024,
  trainingCodeApi: { upload: (...a: unknown[]) => upload(...a) },
}));

function setup() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <VisionFinetuneWizard wsId="w1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('VisionFinetuneWizard', () => {
  beforeEach(() => {
    start.mockClear();
    upload.mockClear();
  });

  it('walks model, images, settings and review, then starts the job', async () => {
    setup();
    await screen.findByText('ResNet A');
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    const file = new File(['zip'], 'cats.zip', { type: 'application/zip' });
    await userEvent.upload(await screen.findByLabelText('Image archive'), file);
    await waitFor(() => expect(screen.getByText(/cats\.zip/)).toBeTruthy());
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    await userEvent.type(await screen.findByLabelText('Name'), 'cats');
    await userEvent.type(screen.getByLabelText('Epochs'), '8');
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));

    expect(await screen.findByTestId('finetune-review')).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: 'Start fine-tuning' }));
    await waitFor(() => expect(start).toHaveBeenCalled());
    expect(start).toHaveBeenCalledWith('w1', expect.objectContaining({
      project_id: 'p1',
      name: 'cats',
      task: 'classification',
      base_model: 'cls-a',
      dataset_bundle_id: 'b1',
      config: { epochs: 8 },
      use_gpu: true,
    }));
    expect(await screen.findByRole('status')).toHaveTextContent(/Started: cats/);
  });

  it('needs the licence confirmation for weights without a licence of their own', async () => {
    setup();
    await userEvent.click(await screen.findByLabelText(/Model B/));
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/checked the terms/i);
    await userEvent.click(screen.getByRole('checkbox', { name: /I checked the terms/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByLabelText('Image archive')).toBeTruthy();
  });

  it('does not leave the images step without an uploaded archive', async () => {
    setup();
    await screen.findByText('ResNet A');
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Next' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Upload the archive/);
  });
});

describe('vision wizard helpers', () => {
  const s = { ...INITIAL, baseModel: 'cls-a', bundleId: 'b1', name: 'n', projectId: 'p1' };
  it('checks settings against the ranges of the server', () => {
    expect(stepProblem('options', { ...s, hyper: { epochs: '99' } }, catalog)).toBe('badNumber');
    expect(stepProblem('options', { ...s, hyper: { epochs: '2.5' } }, catalog)).toBe('badNumber');
    expect(stepProblem('options', { ...s, hyper: { epochs: '3' } }, catalog)).toBeNull();
    expect(stepProblem('options', { ...s, timeoutMinutes: '0' }, catalog)).toBe('badTimeout');
    expect(stepProblem('options', { ...s, name: ' ' }, catalog)).toBe('noName');
  });
  it('builds a body with only what was set', () => {
    const body = buildBody({ ...s, hyper: { epochs: '3', seed: '' }, registerName: ' cats ', timeoutMinutes: '30' }, catalog);
    expect(body).toMatchObject({ base_model: 'cls-a', config: { epochs: 3 }, register_name: 'cats', timeout_minutes: 30 });
    expect('accept_weights_terms' in body).toBe(false);
    expect('agent_id' in body).toBe(false);
  });
});
