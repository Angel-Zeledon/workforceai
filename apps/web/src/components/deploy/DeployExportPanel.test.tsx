import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DeployExportPanel } from './DeployExportPanel';
import { buildSdkSnippet, pickDefaultTrial, selectCandidates } from './deployExport.helpers';
import { trialKitPath } from '@/api/endpoints';

const m = vi.hoisted(() => ({
  trialExport: vi.fn(),
  trialKit: vi.fn(),
  trialPromote: vi.fn(),
  trialGet: vi.fn(),
  extList: vi.fn(),
  extCreate: vi.fn(),
  extRotate: vi.fn(),
  extRemove: vi.fn(),
}));

vi.mock('@/api/endpoints', async (orig) => {
  const actual = await orig<typeof import('@/api/endpoints')>();
  return {
    ...actual,
    runsApi: {
      ...actual.runsApi,
      trialExport: m.trialExport,
      trialKit: m.trialKit,
      trialPromote: m.trialPromote,
    },
    trialsApi: { ...actual.trialsApi, get: m.trialGet },
    externalDeploymentsApi: {
      list: m.extList,
      create: m.extCreate,
      rotateKey: m.extRotate,
      remove: m.extRemove,
    },
  };
});

const trials = [
  { id: 'base', model_id: 'dummy', name: 'Baseline', status: 'succeeded', has_artifact: true, is_baseline: true },
  { id: 't1', model_id: 'rf', name: 'Random Forest', status: 'succeeded', has_artifact: true },
  { id: 't2', model_id: 'lr', name: 'Logistic', status: 'succeeded', has_artifact: true },
  { id: 'bad', model_id: 'xx', name: 'Failed', status: 'failed', has_artifact: false },
];

const MONITOR_URL = 'https://studio.test/api/v1/external-deployments/e1/predictions';
const ext = {
  id: 'e1',
  workspace_id: 'ws1',
  deployment_id: 'd1',
  trial_id: 't1',
  name: 'prod-ecs',
  platform: 'aws-ecs',
  url: null,
  key_prefix: 'pcm_ab12',
  key_active: true,
  key_rotated_at: null,
  last_ingest_at: null,
  record_count: 3,
  created_at: null,
  monitor_url: MONITOR_URL,
};

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <DeployExportPanel runId="r1" workspaceId="ws1" trials={trials} defaultTrialId="t1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  m.trialExport.mockResolvedValue(undefined);
  m.trialKit.mockResolvedValue(undefined);
  m.trialGet.mockResolvedValue({ id: 't1', fitted_pipeline_id: null });
  m.extList.mockResolvedValue([]);
});

describe('helpers', () => {
  it('excludes baseline and failed trials from candidates and default', () => {
    expect(selectCandidates(trials).map((t) => t.id)).toEqual(['t1', 't2']);
    expect(pickDefaultTrial(trials, 'base')?.id).toBe('t1');
    expect(pickDefaultTrial(trials, 't2')?.id).toBe('t2');
  });

  it('builds kit path and SDK snippet', () => {
    expect(trialKitPath('r1', 't1', 'aws-ecs')).toBe('/runs/r1/trials/t1/export/kit?target=aws-ecs');
    expect(buildSdkSnippet(MONITOR_URL)).toContain(MONITOR_URL);
  });
});

describe('Download tab', () => {
  it('hits the export route per format for the default (non-baseline) trial', async () => {
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Download joblib' }));
    await waitFor(() => expect(m.trialExport).toHaveBeenCalledWith('r1', 't1', 'joblib', 'rf.joblib'));
    fireEvent.click(screen.getByRole('button', { name: 'Download pickle' }));
    await waitFor(() => expect(m.trialExport).toHaveBeenCalledWith('r1', 't1', 'pickle', 'rf.pkl'));
    fireEvent.click(screen.getByRole('button', { name: 'Download Full bundle (zip)' }));
    await waitFor(() =>
      expect(m.trialExport).toHaveBeenCalledWith('r1', 't1', 'bundle', 'rf_bundle.zip'),
    );
    expect(screen.getByText(/only load files you trust/i)).toBeTruthy();
    // Baseline is not offered in the model picker.
    const picker = screen.getByLabelText('Model to export') as HTMLSelectElement;
    expect(Array.from(picker.options).map((o) => o.value)).toEqual(['t1', 't2']);
  });

  it('disables ONNX with the server reason after a 422', async () => {
    m.trialExport.mockRejectedValueOnce({
      response: { status: 422, data: { detail: 'ONNX is not available for this model family' } },
      isAxiosError: true,
      message: 'x',
    });
    renderPanel();
    fireEvent.click(screen.getByRole('button', { name: 'Download ONNX' }));
    await waitFor(() =>
      expect(
        (screen.getByRole('button', { name: 'Download ONNX' }) as HTMLButtonElement).disabled,
      ).toBe(true),
    );
    expect(screen.getByText(/ONNX is not available for this model family/)).toBeTruthy();
  });
});

describe('Deploy anywhere tab', () => {
  it('has a kit button per target and expandable steps', async () => {
    renderPanel();
    fireEvent.click(screen.getByRole('tab', { name: 'Deploy anywhere' }));
    const targets: Array<[string, string]> = [
      ['Docker', 'docker'],
      ['AWS ECS', 'aws-ecs'],
      ['AWS SageMaker', 'aws-sagemaker'],
      ['Azure Container Apps', 'azure-containerapps'],
      ['Google Cloud Run', 'gcp-cloudrun'],
      ['Kubernetes', 'kubernetes'],
    ];
    for (const [label, target] of targets) {
      fireEvent.click(screen.getByRole('button', { name: `Download kit for ${label}` }));
      await waitFor(() =>
        expect(m.trialKit).toHaveBeenCalledWith('r1', 't1', target, `rf_${target}_kit.zip`),
      );
    }
    expect(screen.getByRole('button', { name: 'Deploy on PyCaret' })).toBeTruthy();
    expect(screen.getByText(/The service has no authentication/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'How to deploy on Kubernetes' }));
    expect(screen.getByText(/Apply the kit manifests with kubectl/)).toBeTruthy();
  });
});

describe('Monitor tab', () => {
  it('shows the key once, then hides it after leaving the tab', async () => {
    m.extCreate.mockResolvedValue({ ...ext, key: 'pcm_SECRETKEY' });
    renderPanel();
    fireEvent.click(screen.getByRole('tab', { name: 'Monitor it' }));
    fireEvent.click(screen.getByRole('button', { name: 'Register deployment' }));
    await screen.findByText(/you won't see this again/i);
    expect(m.extCreate).toHaveBeenCalledWith('ws1', {
      name: 'Random Forest',
      trial_id: 't1',
      platform: 'docker',
    });
    expect(screen.getByLabelText('Ingestion key').textContent).toContain('pcm_SECRETKEY');
    const snippet = screen.getByLabelText('Python SDK snippet').textContent ?? '';
    expect(snippet).toContain(MONITOR_URL);
    const env = screen.getByLabelText('Environment variables').textContent ?? '';
    expect(env).toContain('PYCARET_MONITOR_URL=');
    expect(env).toContain('PYCARET_MONITOR_KEY=');

    fireEvent.click(screen.getByRole('tab', { name: 'Download' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Monitor it' }));
    await screen.findByRole('button', { name: 'Register deployment' });
    expect(screen.queryByLabelText('Ingestion key')).toBeNull();
  });

  it('rotates a key and deletes after a dialog confirm', async () => {
    m.extList.mockResolvedValue([ext, { ...ext, id: 'e2', trial_id: 't2', name: 'other' }]);
    m.extRotate.mockResolvedValue({ ...ext, key: 'pcm_ROTATED' });
    m.extRemove.mockResolvedValue(undefined);
    renderPanel();
    fireEvent.click(screen.getByRole('tab', { name: 'Monitor it' }));
    await screen.findByText('prod-ecs');
    expect(screen.queryByText('other')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Rotate key for prod-ecs' }));
    await waitFor(() => expect(m.extRotate).toHaveBeenCalledWith('e1'));
    await waitFor(() => expect(screen.getByLabelText('Ingestion key').textContent).toContain('pcm_ROTATED'));

    fireEvent.click(screen.getByRole('button', { name: 'Delete prod-ecs' }));
    expect(m.extRemove).not.toHaveBeenCalled();
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: 'Delete deployment' }));
    await waitFor(() => expect(m.extRemove).toHaveBeenCalledWith('e1'));
  });
});
